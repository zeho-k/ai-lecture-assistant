import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from storage import library_db as db
from analysis import local_jobs
from storage import workspace_db as records
from analysis.materials import pack_materials


class ScreenFlowTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LECTURE_DATABASE_URL":"", "LECTURE_DB_PATH":str(Path(directory)/"app.db"),
                                                  "AZURE_OPENAI_API_KEY":""}))
        self.owner = db.authenticate("owner@example.test","password1",True)
        self.other = db.authenticate("other@example.test","password2",True)
        records.add_course(self.owner,"운영체제")
        self.examples = Path(__file__).resolve().parents[1]/"examples"

    def upload(self):
        files = [(name,(self.examples/name).read_bytes()) for name in ("storage.pdf","storage.pptx")]
        name,raw = pack_materials(files)
        self.assertEqual((name,raw),pack_materials(files))
        with patch.object(local_jobs._pool,"submit"):
            local_jobs.submit(self.owner,"운영체제","첫 회차",name,"",raw,b"",2)
            job = local_jobs.pending_jobs(self.owner)[0]["id"]
        local_jobs.process(job)
        self.assertFalse(local_jobs.pending_jobs(self.owner))
        lecture = local_jobs.submit(self.owner,"운영체제","첫 회차",name,"",raw,b"",2)
        preview = db.load_lecture(self.owner,lecture)
        self.assertEqual(preview["refs"],[[0,1],[0,2],[1,1],[1,2]])
        self.assertEqual(preview["paragraphs"],[])
        return lecture

    def test_resume_pending_review_and_deletion(self):
        lecture = self.upload()
        q = {"lecture":lecture,"page":1,"topic":"스토리지","kind":"서술형","answer":"정답","source":"근거","prompt":"설명"}
        run = records.new_quiz(self.owner,[q,q])
        body,_ = records.quiz_run(self.owner,run)
        body["index"] = 1
        body["answers"]["0"] = "내 답"
        records.save_draft(self.owner,run,body)
        self.assertEqual(records.quiz_run(self.owner,run)[0]["index"],1)
        self.assertEqual(records.quiz_run(self.other,run),(None,None))
        body["results"] = [{"score":0,"feedback":"다시 확인"},{"score":None,"feedback":"채점 보류"}]
        records.finish(self.owner,run,body)
        records.finish(self.owner,run,body)
        wrong = db.history(self.owner)
        self.assertEqual(len(wrong),1)
        records.review(self.other,wrong[0]["id"],True)
        self.assertFalse(db.history(self.owner)[0]["reviewed"])
        records.review(self.owner,wrong[0]["id"],True)
        self.assertTrue(db.history(self.owner)[0]["reviewed"])
        body["results"][1] = {"score":1,"feedback":"정답"}
        records.finish(self.owner,run,body,retry_index=1)
        records.finish(self.owner,run,body,retry_index=1)
        self.assertEqual(len(db.history(self.owner)),2)
        records.remove_data(self.owner,"운영체제")
        self.assertEqual(records.quiz_run(self.owner,run),(None,None))
        self.assertFalse(records.courses(self.owner))
        self.assertFalse(db.history(self.owner))

    def test_limits_and_account_scope(self):
        with self.assertRaises(ValueError):
            records.add_course(self.owner,"운영체제")
        lecture = self.upload()
        with self.assertRaises(ValueError):
            records.new_quiz(self.other,[{"lecture":lecture}])
        self.assertEqual(records.used_today(self.other),0)
        for _ in range(records.DAILY_LIMIT):
            records.new_quiz(self.owner,[{"lecture":lecture}])
        with self.assertRaises(ValueError):
            records.new_quiz(self.owner,[{"lecture":lecture}])
        records.change_password(self.owner,"password1","new-password")
        self.assertEqual(db.authenticate("owner@example.test","new-password"),self.owner)
        records.remove_data(self.owner,account=True)
        with self.assertRaises(ValueError):
            db.authenticate("owner@example.test","new-password")
        self.assertEqual(db.authenticate("other@example.test","password2"),self.other)
