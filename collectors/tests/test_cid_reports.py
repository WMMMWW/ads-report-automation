from __future__ import annotations

from django.test import SimpleTestCase

from collectors.services.cid_reports import CID_PROJECT_NAMES, _find_project


class CidProjectLookupTests(SimpleTestCase):
    def test_calcium_gluconate_matches_named_project(self):
        project_name = "152240.葡萄糖钙片-腾讯pdd-起起-普药"
        switch_list = {"data": {"projects": [{"UserName": project_name, "UserId": 152240}]}}

        self.assertIn(project_name, CID_PROJECT_NAMES["葡萄糖酸钙"])
        self.assertEqual(_find_project(switch_list, CID_PROJECT_NAMES["葡萄糖酸钙"]), 152240)

    def test_tianma_matches_project_name_shown_in_page(self):
        for name in (
            "151405.天麻胶囊-腾讯pdd-起起-普药",
            "天麻胶囊-腾讯pdd-起起-普药",
        ):
            with self.subTest(name=name):
                switch_list = {"data": {"projects": [{"UserName": name, "UserId": 151405}]}}
                self.assertEqual(_find_project(switch_list, CID_PROJECT_NAMES["天麻胶囊"]), 151405)

    def test_tianma_no_longer_matches_the_incorrect_inferred_name(self):
        switch_list = {
            "data": {
                "projects": [
                    {"UserName": "普药-起起-腾讯pdd(天麻胶囊）", "UserId": 888},
                ]
            }
        }

        self.assertIsNone(_find_project(switch_list, CID_PROJECT_NAMES["天麻胶囊"]))
