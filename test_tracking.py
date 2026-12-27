import unittest
import nas


def detect(x):
    return (.85, 7, (x-25, 260, x+25, 340))


class Tracking(unittest.TestCase):
    def run_tracks(self, frames, dt=.2):
        tracker = nas.VehicleTracker([(100, 320), (350, 320)])
        return [p for i, xs in enumerate(frames)
                for p in tracker.update(i*dt, list(map(detect,xs)), None, False, False)]

    def test_following(self):
        frames = [[x for x in (a, a-200) if 0 < x < 650] for a in range(50,801,100)]
        self.assertEqual([p[1] for p in self.run_tracks(frames)], ['A-B','A-B'])

    def test_fast(self):
        self.assertEqual(self.run_tracks([[30],[210],[390]])[0][1], 'A-B')
        self.assertEqual(self.run_tracks([[420],[240],[60]])[0][1], 'B-A')

    def test_late_confirmation(self):
        self.assertEqual(len(self.run_tracks([[90],[360],[490]], .4)), 1)
        self.assertFalse(self.run_tracks([[90],[360]], .4))

    def test_one_line(self):
        self.assertFalse(self.run_tracks([[70],[110],[140],[120],[80]]))

    def test_light(self):
        mode = nas.LightMode()
        self.assertEqual([mode.update(i,v) for i,v in enumerate(
            [80,160,160,90,130,130,130,130,130,110,90,90,90,90,90])],
            [True]*8+[False]*6+[True])

    def test_motion_without_model(self):
        from PIL import Image
        motion = nas.LineMotion([(20, 30), (80, 30)])
        gray = Image.new("L", (100, 60))
        self.assertFalse(motion.update(0, gray, None, True, False))
        gray.paste(200, (10, 0, 30, 60))
        self.assertFalse(motion.update(.1, gray, None, True, False))
        gray.paste(200, (70, 0, 90, 60))
        result = motion.update(.6, gray, None, True, False)
        self.assertEqual(result[0][:2], (.5, "A-B"))
        self.assertFalse(result[0][2][-1])

    def test_period(self):
        import json
        import sqlite3
        from unittest.mock import Mock, patch
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.create_function("local_hour", 1, nas.local_hour)
        db.executescript("""
            CREATE TABLE photo(name, speed, color, vehicle, size);
            CREATE TABLE measurement(name, speed, direction);
            INSERT INTO measurement VALUES ('20261025T000000000000Z-00000000.jpg',40,'A-B'),
                ('20261025T010000000000Z-00000000.jpg',20,'B-A'),
                ('20261025T020000000000Z-00000000.jpg',10,NULL);
            INSERT INTO photo SELECT name,speed,'Blauw','Personenauto',1 FROM measurement WHERE speed != 20;
        """)
        page = Mock(client_address=("127.0.0.1", 1))
        page.local_host.return_value = nas.ADDRESS
        page.reply.side_effect = lambda data, mime: json.loads(data)
        with patch.object(nas, "archive", db, create=True):
            page.path = "/foto-statistieken?dag=2026-10-25&uur=02"
            stats = nas.Page.do_GET(page)
            self.assertEqual(stats["overall"]["measured"], 2)
            self.assertEqual(stats["overall"]["average"], 30)
            self.assertEqual(stats["counts"][0]["count"], 1)
            page.path = "/foto-overzicht?uur=02&snel=1"
            self.assertEqual([p["speed"] for p in nas.Page.do_GET(page)["photos"]], [40])
            page.path = "/foto-overzicht?dag=2026-10-26"
            self.assertEqual(nas.Page.do_GET(page)["photos"], [])

            for filters, photos, measured in [
                ("dag=2026-10-25&uur=02&min=40&max=40&kleur=Blauw&type=Personenauto&richting=A-B",1,1),
                ("richting=B-A",0,1), ("richting=B-A&kleur=Blauw",0,0),
                ("richting=Onbekend",1,1), ("max=20",1,2), ("snel=1",1,1),
                ("kleur=Zwart",0,0), ("type=Bestelauto",0,0), ("",2,3)]:
                with self.subTest(filters=filters):
                    page.path = "/foto-overzicht?" + filters
                    self.assertEqual(len(nas.Page.do_GET(page)["photos"]), photos)
                    page.path = "/foto-statistieken?" + filters
                    stats = nas.Page.do_GET(page)
                    self.assertEqual(sum(r["count"] for r in stats["counts"]), photos)
                    self.assertEqual(stats["overall"]["measured"], measured)
            page.path = "/foto-overzicht?richting=xyz"
            nas.Page.do_GET(page)
            page.send_error.assert_called_once_with(400)

    def test_dark_road_daylight(self):
        mode = nas.LightMode()
        self.assertFalse(mode.update(0, 71, 252))
        for t in range(1, 6):
            mode.update(t, 65, 34)
        self.assertTrue(mode.dark)
        self.assertTrue(mode.update(6, 71, 252))
        self.assertFalse(mode.update(10, 71, 252))
