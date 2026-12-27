import os
import tempfile
import unittest
from pathlib import Path

from medsafe import alerts, chat, db, engine, extract, seed


class MedSafeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.db_file = Path(cls.tmp) / "test.db"
        cls.conn = db.bootstrap(cls.db_file)
        cls.lexicon = seed.build_lexicon(cls.conn)

    def extract_one(self, text):
        result = extract.extract(text, self.lexicon)
        return result["items"][0]

    # --- dataset -----------------------------------------------------------
    def test_dataset_loaded(self):
        counts = {k: self.conn.execute(f"SELECT COUNT(*) FROM {k}").fetchone()[0]
                  for k in ("drugs", "brands", "interaction_rules", "duplicate_rules", "allergy_rules")}
        self.assertEqual(counts["drugs"], 62)
        self.assertGreaterEqual(counts["brands"], 1500)
        self.assertGreaterEqual(counts["interaction_rules"], 45)

    def test_every_brand_points_at_a_drug(self):
        orphans = self.conn.execute(
            "SELECT b.brand_id FROM brands b LEFT JOIN drugs d ON d.drug_id = b.drug_id"
            " WHERE d.drug_id IS NULL").fetchall()
        self.assertEqual(orphans, [])

    def test_severities_are_valid(self):
        bad = self.conn.execute(
            "SELECT rule_id FROM interaction_rules WHERE severity NOT IN"
            " ('contraindicated','major','moderate','minor')").fetchall()
        self.assertEqual(bad, [])

    # --- extraction --------------------------------------------------------
    def test_arabic_brand_dose_frequency(self):
        item = self.extract_one("ماريفان 5 مجم قرص مرة يوميا")
        self.assertEqual(item.drug_id, "warfarin")
        self.assertEqual(item.dose, "5 mg")
        self.assertEqual(item.form, "tablet")
        self.assertEqual(item.frequency, "once daily")
        self.assertEqual(item.route, "oral")
        self.assertFalse(item.needs_review)

    def test_english_brand_and_interval(self):
        item = self.extract_one("Tramal 50 mg capsule every 8 hours for 5 days")
        self.assertEqual(item.drug_id, "tramadol")
        self.assertEqual(item.dose, "50 mg")
        self.assertIn("every 8 hours", item.frequency)
        self.assertEqual(item.duration, "5 days")

    def test_arabic_indic_digits(self):
        item = self.extract_one("بانادول ٥٠٠ مجم قرص عند اللزوم")
        self.assertEqual(item.drug_id, "paracetamol")
        self.assertEqual(item.dose, "500 mg")
        self.assertEqual(item.frequency, "as needed")

    def test_spelling_variant_is_matched(self):
        item = self.extract_one("بانادول 500 مجم قرص مرة يوميا")
        self.assertEqual(item.drug_id, "paracetamol")

    def test_unknown_line_is_flagged_not_dropped(self):
        result = extract.extract("نيوروتون امبول مرة يوميا", self.lexicon)
        self.assertEqual(len(result["items"]), 1)
        self.assertIsNone(result["items"][0].drug_id)
        self.assertEqual(result["items"][0].needs_review, 1)
        self.assertEqual(result["unmatched_lines"], ["نيوروتون امبول مرة يوميا"])

    def test_two_brands_on_one_line_are_split(self):
        result = extract.extract("Concor 5 mg once daily and Panadol 500 mg as needed", self.lexicon)
        ids = [i.drug_id for i in result["items"]]
        self.assertEqual(ids, ["bisoprolol", "paracetamol"])

    def test_duration_in_arabic(self):
        item = self.extract_one("كلاسيد 500 مجم قرص كل 12 ساعة لمدة 7 أيام")
        self.assertEqual(item.duration, "7 days")

    # --- checking ----------------------------------------------------------
    def test_warfarin_nsaid_is_major_with_mechanism(self):
        findings = engine.check_patient(self.conn, "p-1001")
        hit = [f for f in findings if f.rule_id == "ix_warfarin_nsaid"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0].severity, "major")
        self.assertTrue(hit[0].mechanism)
        self.assertTrue(hit[0].management)

    def test_class_rule_fires_for_class_member(self):
        # enalapril + spironolactone comes from a class:ACE inhibitor rule
        findings = engine.check_patient(self.conn, "p-1002")
        self.assertIn("ix_acei_spironolactone", {f.rule_id for f in findings})

    def test_allergy_same_substance(self):
        findings = engine.check_patient(self.conn, "p-1008")
        allergy = [f for f in findings if f.kind == "allergy"]
        self.assertTrue(allergy)
        self.assertEqual(allergy[0].severity, "contraindicated")
        self.assertEqual(allergy[0].drug_a, "diclofenac")

    def test_duplicate_same_substance(self):
        findings = engine.check_patient(self.conn, "p-1001")
        dup = [f for f in findings if f.kind == "duplicate"]
        self.assertEqual(len(dup), 1)
        self.assertIn("diclofenac", dup[0].title.lower())

    def test_duplicate_class(self):
        findings = engine.check_patient(self.conn, "p-1007")
        self.assertIn("dup_ppi", {f.rule_id for f in findings})

    def test_renal_rule(self):
        findings = engine.check_patient(self.conn, "p-1002")
        renal = [f for f in findings if f.kind == "renal" and f.drug_a == "metformin"]
        self.assertEqual(renal[0].severity, "contraindicated")

    def test_candidate_screen_does_not_persist(self):
        before = self.conn.execute("SELECT COUNT(*) FROM patient_medications").fetchone()[0]
        findings = engine.check_patient(self.conn, "p-1002", extra_drug_ids=["ibuprofen"])
        after = self.conn.execute("SELECT COUNT(*) FROM patient_medications").fetchone()[0]
        self.assertEqual(before, after)
        self.assertIn("ibuprofen", {f.drug_a for f in findings} | {f.drug_b for f in findings})

    def test_severity_ordering(self):
        findings = engine.check_patient(self.conn, "p-1002")
        ranks = [f.severity_rank for f in findings]
        self.assertEqual(ranks, sorted(ranks, reverse=True))

    # --- alert lifecycle ---------------------------------------------------
    def test_acknowledged_survives_resync(self):
        findings = engine.check_patient(self.conn, "p-1003")
        alerts.sync_patient(self.conn, "p-1003")
        target = findings[0]
        alert = self.conn.execute("SELECT * FROM alerts WHERE trigger_key = ?",
                                  (target.trigger_key,)).fetchone()
        alerts.acknowledge(self.conn, alert["alert_id"], "Dr Test", "reviewed")
        alerts.sync_patient(self.conn, "p-1003")
        after = self.conn.execute("SELECT * FROM alerts WHERE alert_id = ?",
                                  (alert["alert_id"],)).fetchone()
        self.assertEqual(after["status"], "acknowledged")
        self.assertEqual(after["acknowledged_by"], "Dr Test")

    def test_resolved_when_drug_stops_and_reopens(self):
        alerts.sync_patient(self.conn, "p-1005")
        keys = [r["trigger_key"] for r in self.conn.execute(
            "SELECT trigger_key FROM alerts WHERE patient_id='p-1005' AND status='open'")]
        self.assertTrue(keys)
        self.conn.execute(
            "UPDATE patient_medications SET status='stopped' WHERE patient_id='p-1005'"
            " AND drug_id='calcium_carbonate'")
        self.conn.commit()
        alerts.sync_patient(self.conn, "p-1005")
        statuses = [r["status"] for r in self.conn.execute(
            "SELECT status FROM alerts WHERE trigger_key = ?", (keys[0],))]
        self.assertEqual(statuses, ["resolved"])
        self.conn.execute(
            "UPDATE patient_medications SET status='active' WHERE patient_id='p-1005'"
            " AND drug_id='calcium_carbonate'")
        self.conn.commit()
        alerts.sync_patient(self.conn, "p-1005")
        statuses = [r["status"] for r in self.conn.execute(
            "SELECT status FROM alerts WHERE trigger_key = ?", (keys[0],))]
        self.assertEqual(statuses, ["open"])

    def test_import_prescription_creates_meds_and_alerts(self):
        rx = self.conn.execute(
            "SELECT prescription_id FROM prescriptions WHERE patient_id='p-1004'"
            " AND status='received'").fetchone()
        before = self.conn.execute(
            "SELECT COUNT(*) FROM patient_medications WHERE patient_id='p-1004'"
            " AND status='active'").fetchone()[0]
        result = seed.import_prescription(self.conn, rx["prescription_id"], "test")
        after = self.conn.execute(
            "SELECT COUNT(*) FROM patient_medications WHERE patient_id='p-1004'"
            " AND status='active'").fetchone()[0]
        self.assertEqual(after - before, result["added"])
        rules = {r["rule_id"] for r in self.conn.execute(
            "SELECT rule_id FROM alerts WHERE patient_id='p-1004' AND status='open'")}
        self.assertIn("ix_simvastatin_clarithromycin", rules)
        self.assertIn("allergy_direct", rules)


class ChatLanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.bootstrap(Path(tempfile.mkdtemp()) / "chat.db")

    def ask(self, text):
        chat.SESSIONS.clear()
        result = chat.handle(self.conn, "t", text)
        drugs = {d["drug_id"] for d in result["state"]["drugs"]}
        return drugs, [m["kind"] for m in result["messages"]]

    def test_attached_article_and_conjunction(self):
        drugs, _ = self.ask("البروفين والوارفارين")
        self.assertEqual(drugs, {"ibuprofen", "warfarin"})

    def test_names_starting_with_prefix_letters_stay_whole(self):
        drugs, _ = self.ask("وارفارين و الدكتون")
        self.assertEqual(drugs, {"warfarin", "spironolactone"})

    def test_remove_with_article(self):
        self.ask("وارفارين وبروفين")
        result = chat.handle(self.conn, "t", "امسح البروفين")
        self.assertEqual([d["drug_id"] for d in result["state"]["drugs"]], ["warfarin"])

    def test_remove_never_adds_a_drug(self):
        drugs, kinds = self.ask("امسحلي البروفين")
        self.assertEqual(drugs, set())
        self.assertEqual(kinds, ["not-listed"])

    def test_filler_words_are_not_reported_as_drugs(self):
        _, kinds = self.ask("انا عندي كونكور وباخد بروفين")
        self.assertNotIn("unknown-word", kinds)

    def test_patient_context_is_called_out(self):
        _, kinds = self.ask("هل بروفين ينفع للحامل")
        self.assertIn("context", kinds)

    def test_unknown_drug_is_still_reported(self):
        _, kinds = self.ask("وارفارين ومش عارف ايه زانتاك")
        self.assertIn("unknown-word", kinds)


class QtCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.bootstrap(Path(tempfile.mkdtemp()) / "qt.db")

    def rules(self, *ids):
        return {f.rule_id for f in chat.check_pair(self.conn, list(ids))}

    def test_amiodarone_with_clarithromycin_is_flagged(self):
        self.assertIn("ix_qt_additive", self.rules("amiodarone", "clarithromycin"))

    def test_amiodarone_with_other_qt_drugs_is_flagged(self):
        for other in ("azithromycin", "ciprofloxacin", "citalopram", "ondansetron"):
            self.assertIn("ix_qt_additive", self.rules("amiodarone", other), other)

    def test_substitute_does_not_bring_its_own_qt_interaction(self):
        chat.SESSIONS.clear()
        result = chat.handle(self.conn, "qt", "كوردارون وكلاسيد")
        cards = [c for m in result["messages"] for c in m.get("cards", [])]
        self.assertTrue(cards)
        for card in cards:
            alt = card["alternative"]
            if alt:
                self.assertNotIn("ix_qt_additive", self.rules("amiodarone", alt["drug_id"]))


class CatalogueCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.bootstrap(Path(tempfile.mkdtemp()) / "cov.db")

    def rules(self, *ids):
        return {f.rule_id: f.severity for f in chat.check_pair(self.conn, list(ids))}

    def ask(self, text):
        chat.SESSIONS.clear()
        result = chat.handle(self.conn, "cov", text)
        return [c for m in result["messages"] for c in m.get("cards", [])], result

    # --- guards: a rule or class added later cannot ship without Arabic text
    def test_every_interaction_rule_has_arabic_text(self):
        for rule_id in [r[0] for r in self.conn.execute("SELECT rule_id FROM interaction_rules")]:
            ar = chat.AR_RULES.get(rule_id)
            self.assertTrue(ar and ar["mechanism_ar"].strip() and ar["management_ar"].strip(), rule_id)

    def test_every_duplicate_rule_has_arabic_text(self):
        for rule_id in [r[0] for r in self.conn.execute("SELECT rule_id FROM duplicate_rules")]:
            ar = chat.AR_DUPLICATES.get(rule_id)
            self.assertTrue(ar and ar["message_ar"].strip() and ar["management_ar"].strip(), rule_id)

    def test_every_drug_class_has_an_arabic_label(self):
        classes = set()
        for (cls_,) in self.conn.execute("SELECT classes FROM drugs"):
            classes.update(c for c in (cls_ or "").split("|") if c and not c.startswith("CYP"))
        self.assertEqual(sorted(c for c in classes if c not in chat.CLASS_AR), [])

    # --- the gaps this change closes
    def test_sildenafil_with_nitroglycerin_is_contraindicated(self):
        self.assertEqual(self.rules("sildenafil", "nitroglycerin").get("ix_sildenafil_nitrate"), "contraindicated")

    def test_sildenafil_nitroglycerin_through_the_chat(self):
        cards, _ = self.ask("سيلدينافيل ونيتروجلسرين")
        self.assertEqual([c["severity"] for c in cards], ["contraindicated"])
        self.assertFalse(cards[0]["missing_ar"])

    def test_erythromycin_is_found_by_its_arabic_spellings(self):
        for spelling in ("اريثروميسين", "إريثروميسين", "ارثروميسين", "erythromycin", "ايريثروسين"):
            chat.SESSIONS.clear()
            result = chat.handle(self.conn, "e", spelling)
            ids = [d["drug_id"] for d in result["state"]["drugs"]]
            self.assertEqual(ids, ["erythromycin"], spelling)

    def test_erythromycin_with_simvastatin_is_contraindicated(self):
        cards, _ = self.ask("اريثروميسين وزوكور")
        self.assertEqual([c["severity"] for c in cards], ["contraindicated"])
        self.assertFalse(cards[0]["missing_ar"])

    def test_erythromycin_rules(self):
        for other, rule in (("warfarin", "ix_warfarin_erythromycin"),
                            ("carbamazepine", "ix_carbamazepine_erythromycin"),
                            ("theophylline", "ix_erythromycin_theophylline"),
                            ("atorvastatin", "ix_atorvastatin_erythromycin"),
                            ("digoxin", "ix_digoxin_macrolide")):
            self.assertIn(rule, self.rules("erythromycin", other), other)

    def test_digoxin_macrolide_covers_the_whole_class(self):
        for macrolide in ("clarithromycin", "azithromycin", "erythromycin"):
            self.assertIn("ix_digoxin_macrolide", self.rules("digoxin", macrolide), macrolide)

    def test_two_macrolides_are_a_duplicate(self):
        self.assertIn("dup_macrolide", self.rules("erythromycin", "clarithromycin"))

    def test_haloperidol_and_fluconazole_join_the_qt_rule(self):
        for a, b in (("haloperidol", "amiodarone"), ("haloperidol", "ondansetron"),
                     ("fluconazole", "clarithromycin"), ("fluconazole", "amiodarone"),
                     ("haloperidol", "erythromycin")):
            self.assertIn("ix_qt_additive", self.rules(a, b), f"{a}+{b}")

    def test_a_qt_substitute_is_never_a_qt_drug_for_a_qt_partner(self):
        cards, _ = self.ask("اريثروميسين واميودارون")
        self.assertTrue(cards)
        for card in cards:
            self.assertIsNone(card["alternative"])


if __name__ == "__main__":
    unittest.main()


class ClinicalDepthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.db_file = Path(cls.tmp) / "depth.db"
        os.environ["MEDSAFE_DB"] = str(cls.db_file)
        cls.conn = db.bootstrap(cls.db_file)

    def test_ckd_epi_reference_value(self):
        # 50 year old man, creatinine 1.0 mg/dL -> about 92 mL/min/1.73m2
        egfr = engine.ckd_epi_2021(1.0, 50, "M")
        self.assertTrue(88 <= egfr <= 96, egfr)
        female = engine.ckd_epi_2021(1.0, 50, "F")
        self.assertLess(female, egfr)

    def test_patient_egfr_is_computed_not_stored(self):
        row = self.conn.execute(
            "SELECT creatinine_mg_dl, egfr, age, sex FROM patients WHERE patient_id='p-1002'").fetchone()
        expected = engine.ckd_epi_2021(row["creatinine_mg_dl"], row["age"], row["sex"])
        self.assertAlmostEqual(row["egfr"], expected, places=1)

    def test_renal_rule_from_file(self):
        findings = engine.check_patient(self.conn, "p-1002")
        metformin = [f for f in findings if f.rule_id == "renal:metformin:30"]
        self.assertEqual(len(metformin), 1)
        self.assertEqual(metformin[0].severity, "contraindicated")
        self.assertTrue(metformin[0].management)
        # the tightest applicable threshold wins, not both
        self.assertEqual(len([f for f in findings if f.rule_id == "renal:metformin:45"]), 0)

    def test_dose_ceiling_is_computed_from_dose_and_frequency(self):
        findings = engine.check_patient(self.conn, "p-1006")
        dose = [f for f in findings if f.kind == "dose"]
        self.assertEqual(len(dose), 1)
        self.assertEqual(dose[0].drug_a, "ibuprofen")
        self.assertIn("3200", dose[0].detail)
        self.assertEqual(dose[0].severity, "major")

    def test_times_per_day(self):
        self.assertEqual(engine.times_per_day("four times daily"), 4.0)
        self.assertEqual(engine.times_per_day("every 8 hours (three times daily)"), 3.0)
        self.assertIsNone(engine.times_per_day("as needed"))
        self.assertIsNone(engine.times_per_day(""))

    def test_drug_disease_rule_fires_once_per_drug_and_condition(self):
        findings = engine.check_patient(self.conn, "p-1007")
        hits = [f for f in findings if f.kind == "condition" and f.drug_a == "aspirin"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].severity, "major")

    def test_trigger_keys_are_patient_scoped(self):
        a = {f.trigger_key for f in engine.check_patient(self.conn, "p-1001")}
        b = {f.trigger_key for f in engine.check_patient(self.conn, "p-1008")}
        self.assertEqual(a & b, set())

    def test_map_labels_are_letters_only(self):
        self.assertEqual(engine.short_label("Concor 5", "Concor 5"), "C")
        self.assertEqual(engine.short_label("Amoxicillin/clavulanate"), "AC")
        for brand in ("Concor 5 mg", "Brufen 400", "Lasix 40"):
            label = engine.short_label(brand, brand)
            self.assertTrue(label.isalpha(), label)

    def test_map_payload_shape(self):
        from medsafe.app import build_map
        meds = engine.active_meds(self.conn, "p-1001")
        findings = engine.check_patient(self.conn, "p-1001")
        payload = build_map(meds, findings)
        self.assertEqual(len(payload["nodes"]), len({m["drug_id"] for m in meds}))
        self.assertTrue(payload["edges"])
        ids = {n["id"] for n in payload["nodes"]}
        for edge in payload["edges"]:
            self.assertIn(edge["a"], ids)
            self.assertIn(edge["b"], ids)
            self.assertTrue(edge["anchor"])
        for node in payload["nodes"]:
            self.assertTrue(node["label"].isalpha(), node)

    def test_patient_page_ships_the_map_script(self):
        from fastapi.testclient import TestClient
        from medsafe.app import app
        with TestClient(app) as client:
            page = client.get("/patients/p-1002")
            self.assertEqual(page.status_code, 200)
            body = page.text
            self.assertIn('id="ixmap"', body)
            self.assertIn('id="ixmap-data"', body)
            self.assertIn('/static/interaction-map.js', body)
            self.assertIn('"edges"', body)

    def test_audit_page_and_signoff(self):
        from fastapi.testclient import TestClient
        from medsafe.app import app
        with TestClient(app) as client:
            resp = client.post("/patients/p-1003/signoff",
                               data={"status": "reviewed", "note": "checked in clinic"},
                               follow_redirects=False)
            self.assertEqual(resp.status_code, 303)
            row = self.conn.execute(
                "SELECT review_status, reviewed_by FROM patients WHERE patient_id='p-1003'").fetchone()
            self.assertEqual(row["review_status"], "reviewed")
            audit = client.get("/audit")
            self.assertEqual(audit.status_code, 200)
            self.assertIn("review.reviewed", audit.text)


class RestartTests(unittest.TestCase):
    """A supervisor demo restarts the app. The second boot must be a no-op, not a crash."""

    TABLES = ("drugs", "brands", "interaction_rules", "duplicate_rules", "allergy_rules",
              "renal_rules", "dose_rules", "condition_rules", "patients",
              "patient_medications", "alerts")

    def test_second_boot_on_the_same_database_succeeds(self):
        saved = os.environ.pop("MEDSAFE_DB", None)
        try:
            path = Path(tempfile.mkdtemp()) / "restart.db"
            first = db.bootstrap(path)
            counts_first = {t: first.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                            for t in self.TABLES}
            alerts_first = first.execute(
                "SELECT COUNT(*) FROM alerts WHERE status = 'open'").fetchone()[0]
            first.close()

            second = db.bootstrap(path)  # must not raise
            counts_second = {t: second.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                             for t in self.TABLES}
            self.assertEqual(counts_first, counts_second)
            self.assertEqual(
                alerts_first,
                second.execute("SELECT COUNT(*) FROM alerts WHERE status = 'open'").fetchone()[0])
            self.assertGreater(counts_second["renal_rules"], 0)
            self.assertGreater(counts_second["dose_rules"], 0)
            self.assertGreater(counts_second["condition_rules"], 0)

            # the files did not change, so the loader must not run again at all
            self.assertFalse(db.knowledge_is_stale(second, db.load_dataset()))

            for table, keys in (("renal_rules", "drug_id, egfr_below"),
                                ("dose_rules", "drug_id"),
                                ("condition_rules", "rule_id"),
                                ("drugs", "drug_id"), ("brands", "brand_id")):
                dupes = second.execute(
                    f"SELECT {keys}, COUNT(*) n FROM {table} GROUP BY {keys} HAVING n > 1").fetchall()
                self.assertEqual([dict(d) for d in dupes], [], f"duplicate rows in {table}")
            second.close()
        finally:
            if saved is not None:
                os.environ["MEDSAFE_DB"] = saved

    def test_third_boot_after_a_file_change_reloads_once(self):
        saved = os.environ.pop("MEDSAFE_DB", None)
        try:
            tmp = Path(tempfile.mkdtemp())
            data = tmp / "data"
            import shutil
            shutil.copytree(Path(db.__file__).resolve().parent.parent / "data", data)
            path = tmp / "changed.db"
            conn = db.bootstrap(path, data_dir=data)
            before = conn.execute("SELECT COUNT(*) FROM dose_rules").fetchone()[0]
            conn.close()

            # drop one dose rule: the loader should reload the tables, once, without clashing
            lines = (data / "dose_rules.psv").read_text().splitlines()
            (data / "dose_rules.psv").write_text("\n".join(lines[:-1]) + "\n")
            conn = db.bootstrap(path, data_dir=data)
            after = conn.execute("SELECT COUNT(*) FROM dose_rules").fetchone()[0]
            self.assertEqual(after, before - 1)
            conn.close()
            # and the boot after that is stable again
            conn = db.bootstrap(path, data_dir=data)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM dose_rules").fetchone()[0], after)
            conn.close()
        finally:
            if saved is not None:
                os.environ["MEDSAFE_DB"] = saved


class BrandDictionaryTests(unittest.TestCase):
    """The brand layer now comes from the open Egyptian drug catalogue."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.conn = db.bootstrap(Path(cls.tmp) / "brands.db")
        cls.lexicon = seed.build_lexicon(cls.conn)

    def test_every_substance_has_a_brand(self):
        missing = self.conn.execute(
            "SELECT drug_id FROM drugs WHERE drug_id NOT IN (SELECT DISTINCT drug_id FROM brands)"
        ).fetchall()
        self.assertEqual([r["drug_id"] for r in missing], [])

    def test_every_brand_has_an_arabic_alias(self):
        without = self.conn.execute(
            "SELECT COUNT(*) n FROM brands WHERE brand_name_ar IS NULL OR TRIM(brand_name_ar) = ''"
        ).fetchone()["n"]
        self.assertEqual(without, 0)

    def test_dictionary_is_mostly_open_catalogue(self):
        rows = self.conn.execute(
            "SELECT source, COUNT(*) n FROM brands GROUP BY source").fetchall()
        counts = {r["source"]: r["n"] for r in rows}
        open_rows = sum(n for src, n in counts.items() if src.startswith("egyptian-drug-database"))
        curated = sum(n for src, n in counts.items() if src.startswith("curated"))
        self.assertGreater(open_rows, 1500)
        self.assertLess(curated, 50)

    def test_open_catalogue_brand_resolves(self):
        item = extract.extract("Augmentin 1 gm tab twice daily", self.lexicon)["items"][0]
        self.assertEqual(item.drug_id, "amoxicillin_clavulanate")
        self.assertEqual(item.frequency, "twice daily")

    def test_twice_daily_is_not_read_as_once_daily(self):
        for line in ("Cataflam 50 mg tab twice daily", "كونكور 5 مجم قرص مرتين يوميا"):
            item = extract.extract(line, self.lexicon)["items"][0]
            self.assertEqual(item.frequency, "twice daily", line)

    def test_unknown_brand_is_not_force_matched(self):
        item = extract.extract("نيوروتون امبول مرة يوميا", self.lexicon)["items"][0]
        self.assertIsNone(item.drug_id)
        self.assertEqual(item.needs_review, 1)


class ExtractorDefectTests(unittest.TestCase):
    """Defects found by running the extractor over real Egyptian prescriptions."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.conn = db.bootstrap(Path(cls.tmp) / "defects.db")
        cls.lexicon = seed.build_lexicon(cls.conn)

    def item(self, line):
        return extract.extract(line, self.lexicon)["items"][0]

    def test_decimal_dose_arabic(self):
        item = self.item("لانوكسين 0.25 مجم قرص يوميا")
        self.assertEqual(item.dose, "0.25 mg")
        self.assertNotEqual(item.dose, "25 mg")

    def test_decimal_dose_english(self):
        item = self.item("Concor 2.5 mg tab once daily")
        self.assertEqual(item.dose, "2.5 mg")
        self.assertEqual(item.frequency, "once daily")

    def test_decimal_dose_is_not_dropped_by_normalisation(self):
        from medsafe.terminology import normalize
        self.assertEqual(normalize("0.5 mg"), "0.5 mg")
        self.assertEqual(normalize("٠٫٥ مجم"), "0.5 مجم")

    def test_bare_arabic_daily(self):
        item = self.item("بنادول 500 مجم قرص يوميا")
        self.assertEqual(item.frequency, "once daily")

    def test_arabic_night(self):
        item = self.item("بروفين 400 مجم قرص ليلًا")
        self.assertEqual(item.frequency, "at night")

    def test_arabic_weekly(self):
        for line in ("كونكور 5 مجم قرص كل أسبوع", "كونكور 5 مجم قرص كل الاسبوع"):
            self.assertEqual(self.item(line).frequency, "once weekly", line)

    def test_twice_still_wins_over_bare_daily(self):
        self.assertEqual(self.item("بروفين 400 مجم قرص مرتين يوميا").frequency, "twice daily")
