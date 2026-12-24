import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.agent import BRVAAgent
from src.config import config
from src.context import UserContext
from src.llm import OfflineRuleProvider
from src.memory import AgentMemory
from src.tools.telemetry_tool import analyze_flight_telemetry, validate_telemetry_file


class _FakeUploadedFile:
    """Minimal UploadedFile test double exposing .name and .getvalue()."""

    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data

    def getvalue(self) -> bytes:
        return self._data


class TestTelemetryFileValidation(unittest.TestCase):
    def setUp(self):
        self.memory = AgentMemory()
        self.agent = BRVAAgent(
            memory=self.memory,
            llm_provider=OfflineRuleProvider(),
            enable_enhancements=True,
        )
        self.auth_user = UserContext(
            is_authenticated=True,
            user_id="user_eva_test",
            callsign="EVA777",
            username="Test Pilot",
            rank_name="Captain",
            points=500.0,
            flight_time_hours=120.0,
            delegation_token="valid_delegation_jwt",
            scopes=["dispatch", "profile:read", "routes"],
        )

    # ------------------------------------------------------------------
    # 1. Valid Sample Telemetry CSVs
    # ------------------------------------------------------------------
    def test_valid_sample_csvs_pass_validation(self):
        pass_path = str(Path(config.DATA_DIR) / "sample_flight_pass.csv")
        fail_path = str(Path(config.DATA_DIR) / "sample_flight_fail.csv")

        v_pass = validate_telemetry_file(pass_path)
        self.assertTrue(v_pass["is_valid_telemetry"])
        self.assertEqual(v_pass["status"], "VALID")
        self.assertGreaterEqual(v_pass["row_count"], 10)

        res_pass = analyze_flight_telemetry(pass_path)
        self.assertEqual(res_pass["status"], "SUCCESS")
        self.assertTrue(res_pass["is_passed"])
        self.assertEqual(res_pass["score"], 100)

        v_fail = validate_telemetry_file(fail_path)
        self.assertTrue(v_fail["is_valid_telemetry"])
        self.assertEqual(v_fail["status"], "VALID")

        res_fail = analyze_flight_telemetry(fail_path)
        self.assertEqual(res_fail["status"], "SUCCESS")
        self.assertFalse(res_fail["is_passed"])
        self.assertEqual(res_fail["score"], 95)
        self.assertEqual(len(res_fail["critical_failures"]), 1)

    # ------------------------------------------------------------------
    # 2. Incomplete Sample CSV (Data Sufficiency Gate)
    # ------------------------------------------------------------------
    def test_incomplete_sample_csv_rejected_honestly(self):
        inc_path = str(Path(config.DATA_DIR) / "sample_flight_incomplete.csv")
        v_inc = validate_telemetry_file(inc_path)
        self.assertFalse(v_inc["is_valid_telemetry"])
        self.assertEqual(v_inc["status"], "INSUFFICIENT_DATA")
        self.assertTrue("touchdown_g" in v_inc["error"] or "接地" in v_inc["error"])

        res_inc = analyze_flight_telemetry(inc_path)
        self.assertEqual(res_inc["status"], "INSUFFICIENT_DATA")
        self.assertFalse(res_inc["is_passed"])
        self.assertFalse(res_inc["data_sufficient"])

    # ------------------------------------------------------------------
    # 3. Non-CSV Extensions (.png, .pdf, .txt)
    # ------------------------------------------------------------------
    def test_non_csv_extensions_rejected(self):
        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            for ext, payload in [
                (".png", b"\x89PNG\r\n\x1a\nfake png"),
                (".pdf", b"%PDF-1.4 fake pdf"),
                (".txt", b"hello random text file"),
            ]:
                p = Path(tmp) / f"random{ext}"
                p.write_bytes(payload)
                res = validate_telemetry_file(str(p))
                self.assertFalse(res["is_valid_telemetry"], f"{ext} should be rejected")
                self.assertEqual(res["status"], "INVALID_FILE_TYPE")
                self.assertFalse(res["is_passed"])

    # ------------------------------------------------------------------
    # 4. Binary Magic Bytes Disguised as .csv
    # ------------------------------------------------------------------
    def test_binary_magic_bytes_renamed_to_csv_rejected(self):
        samples = [
            ("fake_pdf.csv", b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"),
            ("fake_png.csv", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"),
            ("fake_zip.csv", b"PK\x03\x04\x14\x00\x00\x00\x08\x00"),
            ("null_bytes.csv", b"timestamp,phase\x00\x00,gs_kts\n"),
        ]
        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            for fname, payload in samples:
                p = Path(tmp) / fname
                p.write_bytes(payload)
                res = validate_telemetry_file(str(p))
                self.assertFalse(res["is_valid_telemetry"], f"{fname} should be rejected")
                self.assertEqual(res["status"], "INVALID_FILE_TYPE")
                self.assertFalse(res["is_passed"])

    # ------------------------------------------------------------------
    # 5. JSON / HTML / XML Disguised as .csv
    # ------------------------------------------------------------------
    def test_json_html_xml_disguised_as_csv_rejected(self):
        samples = [
            ("fake_json.csv", '{"phase": "CRUISE", "gs_kts": 450}'),
            ("fake_array.csv", '[{"phase": "CRUISE"}]'),
            ("fake_html.csv", "<!DOCTYPE html><html><body>not csv</body></html>"),
            ("fake_xml.csv", "<?xml version='1.0'?><flight><phase>CRUISE</phase></flight>"),
        ]
        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            for fname, text in samples:
                p = Path(tmp) / fname
                p.write_text(text, encoding="utf-8")
                res = validate_telemetry_file(str(p))
                self.assertFalse(res["is_valid_telemetry"], f"{fname} should be rejected")
                self.assertEqual(res["status"], "INVALID_FILE_TYPE")

    # ------------------------------------------------------------------
    # 6. Unrelated CSV Schemas (EVA Routes CSV & Random CSV)
    # ------------------------------------------------------------------
    def test_unrelated_csv_schemas_rejected(self):
        routes_path = str(Path(config.DATA_DIR) / "local_fallback_routes.csv")
        v_routes = validate_telemetry_file(routes_path)
        self.assertFalse(v_routes["is_valid_telemetry"])
        self.assertEqual(v_routes["status"], "INVALID_TELEMETRY_SCHEMA")
        self.assertIn("航網", v_routes["error"])

        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            p = Path(tmp) / "expenses.csv"
            p.write_text("date,amount,item\n2026-01-01,150,coffee\n", encoding="utf-8")
            v_rand = validate_telemetry_file(str(p))
            self.assertFalse(v_rand["is_valid_telemetry"])
            self.assertEqual(v_rand["status"], "INVALID_TELEMETRY_SCHEMA")

    # ------------------------------------------------------------------
    # 7. Invalid Aviation Phases & Physically Impossible Data
    # ------------------------------------------------------------------
    def test_invalid_phases_and_impossible_values_rejected(self):
        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            bad_phase = Path(tmp) / "bad_phase.csv"
            bad_phase.write_text(
                "timestamp,phase,ias_kts,gs_kts,alt_ft,touchdown_g\n"
                "00:00:01,FOO,150,150,5000,\n"
                "00:00:02,BAR,120,120,100,1.2\n",
                encoding="utf-8",
            )
            res_phase = validate_telemetry_file(str(bad_phase))
            self.assertFalse(res_phase["is_valid_telemetry"])
            self.assertEqual(res_phase["status"], "INVALID_TELEMETRY_SCHEMA")

            bad_phys = Path(tmp) / "impossible_physics.csv"
            bad_phys.write_text(
                "timestamp,phase,ias_kts,gs_kts,alt_ft,touchdown_g\n"
                "00:00:01,CRUISE,450,9999,35000,\n"
                "00:00:02,TOUCHDOWN,130,130,0,1.2\n",
                encoding="utf-8",
            )
            res_phys = validate_telemetry_file(str(bad_phys))
            self.assertFalse(res_phys["is_valid_telemetry"])
            self.assertEqual(res_phys["status"], "INVALID_TELEMETRY_DATA")

            bad_alt = Path(tmp) / "impossible_alt.csv"
            bad_alt.write_text(
                "timestamp,phase,ias_kts,gs_kts,alt_ft,touchdown_g\n"
                "00:00:01,CRUISE,450,460,-5000,\n"
                "00:00:02,TOUCHDOWN,130,130,0,1.2\n",
                encoding="utf-8",
            )
            res_alt = validate_telemetry_file(str(bad_alt))
            self.assertFalse(res_alt["is_valid_telemetry"])
            self.assertEqual(res_alt["status"], "INVALID_TELEMETRY_DATA")

            bad_g = Path(tmp) / "impossible_g.csv"
            bad_g.write_text(
                "timestamp,phase,ias_kts,gs_kts,alt_ft,touchdown_g\n"
                "00:00:01,CRUISE,450,460,35000,\n"
                "00:00:02,TOUCHDOWN,130,130,0,99.0\n",
                encoding="utf-8",
            )
            res_g = validate_telemetry_file(str(bad_g))
            self.assertFalse(res_g["is_valid_telemetry"])
            self.assertEqual(res_g["status"], "INVALID_TELEMETRY_DATA")

    # ------------------------------------------------------------------
    # 8. Agent Routing, Memory Protection & Web Upload Helpers
    # ------------------------------------------------------------------
    def test_agent_rejects_wrong_files_and_protects_working_memory(self):
        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            bad_csv = Path(tmp) / "fake_routes.csv"
            bad_csv.write_text(
                "Flight Number,Dept. Airport(ICAO),Arr. Airport(ICAO),Aircraft(ICAO)\n"
                "BR198,RCTP,RJAA,B78X\n",
                encoding="utf-8",
            )
            resp1, trace1 = self.agent.run(
                f"請幫我驗證並審查這個上傳檔案：{bad_csv.relative_to(config.DATA_DIR)}",
                user_context=self.auth_user,
                verbose=False,
                return_trace=True,
            )
            tools1 = [s["tool"] for s in trace1 if s["type"] == "tool_call"]
            self.assertIn("analyze_flight_telemetry", tools1)
            self.assertIsNone(self.memory.working_memory.last_csv_path)
            self.assertNotIn("✅ 合格", resp1)
            self.assertIn("拒絕審查", resp1)
            self.assertIn("航網排班表", resp1)

            bad_ext = Path(tmp) / "screenshot.png"
            bad_ext.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            resp2, trace2 = self.agent.run(
                f"請幫我審查這份檔案：{bad_ext.relative_to(config.DATA_DIR)}",
                user_context=self.auth_user,
                verbose=False,
                return_trace=True,
            )
            tools2 = [s["tool"] for s in trace2 if s["type"] == "tool_call"]
            self.assertIn("analyze_flight_telemetry", tools2)
            self.assertIsNone(self.memory.working_memory.last_csv_path)
            self.assertNotIn("✅ 合格", resp2)
            self.assertIn("拒絕審查", resp2)

    def test_web_upload_helpers_save_and_precheck(self):
        from src.ui import web

        with tempfile.TemporaryDirectory(dir=config.DATA_DIR) as tmp:
            with patch.object(web, "_get_upload_dir", return_value=Path(tmp)):
                fake = _FakeUploadedFile(
                    "../../evil dir/test_pass.csv",
                    (Path(config.DATA_DIR) / "sample_flight_pass.csv").read_bytes(),
                )
                saved = web._save_uploaded_telemetry_file(fake)
                self.assertEqual(saved.parent, Path(tmp))
                self.assertEqual(saved.name, "test_pass.csv")
                self.assertTrue(saved.exists())

                val_ok = validate_telemetry_file(str(saved))
                lvl, msg = web._describe_upload_precheck(val_ok)
                self.assertEqual(lvl, "success")
                self.assertIn("有效飛行遙測", msg)

                fake_bad = _FakeUploadedFile("not_a_blackbox.png", b"\x89PNG\r\n\x1a\n")
                saved_bad = web._save_uploaded_telemetry_file(fake_bad)
                val_bad = validate_telemetry_file(str(saved_bad))
                lvl_bad, msg_bad = web._describe_upload_precheck(val_bad)
                self.assertEqual(lvl_bad, "error")
                self.assertIn("INVALID_FILE_TYPE", msg_bad)


if __name__ == "__main__":
    unittest.main()
