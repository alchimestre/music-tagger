"""Unit tests for the parts of rbtag that decide what reaches the database.

No library or pyrekordbox needed: these cover id generation, the smart-playlist id encoding,
vocabulary validation and the normalisation the applier applies to classifier output.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/music-tagger/scripts"))
import rbtag  # noqa: E402


TAXONOMY = {
    "groups": [
        {"tier1": "Techno", "from": ["Techno", "Hard Techno"],
         "tier2": {"Raw / Deep / Hypnotic": "hypnotic", "Hard Techno": "hard"},
         "tier3": ["Hypnotic Tool", "Schranz / Hard"]},
        {"tier1": "World", "from": ["World"],
         "tier2": {"Maghreb & Mashriq": "north africa"},
         "tier3": ["Raï"]},
    ]
}


def write_taxonomy() -> str:
    path = Path(tempfile.mkdtemp()) / "taxonomy.json"
    path.write_text(json.dumps(TAXONOMY))
    return str(path)


def track(cid, **kw):
    base = dict(id=cid, title="T", artist="A", album="", label="", year=2020, bpm=128.0,
                genre="Techno", orig="Techno", path="/x", note="")
    base.update(kw)
    return base


def verdict(tier1="Techno", tier2="Raw / Deep / Hypnotic", tier3=None, **kw):
    return dict(tier1=tier1, tier2=tier2, tier3=tier3, confidence="high", why="evidence", **kw)


class TestIdsAndEncoding(unittest.TestCase):
    def test_new_id_is_numeric_uint32_range_and_unique(self):
        used = set()
        ids = [rbtag.new_id(used) for _ in range(200)]
        self.assertEqual(len(set(ids)), 200)
        for i in ids:
            self.assertTrue(i.isdigit())
            self.assertLessEqual(int(i), 4_200_000_000)

    def test_new_id_skips_a_used_id(self):
        used = {"100000000"}
        with mock.patch.object(rbtag.random, "randint", side_effect=[100_000_000, 100_000_001]):
            self.assertEqual(rbtag.new_id(used), "100000001")
        self.assertIn("100000001", used)

    def test_bitshift_signed_form(self):
        # rekordbox stores unsigned tag/playlist ids as signed 32-bit values in smart playlists
        self.assertEqual(rbtag.left_bitshift(3311044921), -983922375)
        self.assertEqual(rbtag.left_bitshift(2**32 - 1), -1)

    def test_bitshift_keeps_low_ids_positive(self):
        # observed in a real library: playlist 498487854 stores Id="498487854"
        self.assertEqual(rbtag.left_bitshift(498487854), 498487854)
        self.assertEqual(rbtag.left_bitshift(2**31), -(2**31))

    def test_escape_ampersand_and_quote(self):
        self.assertEqual(rbtag.escape("Trance & Psy"), "Trance &amp; Psy")
        self.assertEqual(rbtag.escape('12" Mix'), "12&quot; Mix")

    def test_remap_genre_refs_matches_escaped_names_under_any_operator(self):
        smart = ('<NODE Id="1"><CONDITION PropertyName="genre" Operator="1" ValueUnit="" '
                 'ValueLeft="Drum &amp; Bass" ValueRight=""/><CONDITION PropertyName="genre" '
                 'Operator="2" ValueUnit="" ValueLeft="Drum &amp; Bass" ValueRight=""/>'
                 '<CONDITION PropertyName="artist" Operator="1" ValueUnit="" '
                 'ValueLeft="Drum &amp; Bass" ValueRight=""/></NODE>')
        out = rbtag.remap_genre_refs(smart, {"Drum & Bass": "Bass & Breaks"})
        self.assertEqual(out.count('ValueLeft="Bass &amp; Breaks"'), 2)
        self.assertIn('PropertyName="artist" Operator="1" ValueUnit="" ValueLeft="Drum &amp; Bass"', out)

    def test_remap_genre_refs_leaves_prefix_names_alone(self):
        smart = '<CONDITION PropertyName="genre" Operator="1" ValueUnit="" ValueLeft="House Music" ValueRight=""/>'
        self.assertEqual(rbtag.remap_genre_refs(smart, {"House": "Electronic"}), smart)


class TestTaxonomy(unittest.TestCase):
    def test_loads_and_indexes(self):
        tax = rbtag.load_taxonomy(write_taxonomy())
        self.assertEqual(tax["from"]["Hard Techno"], "Techno")
        self.assertEqual(tax["tier1"], ["Techno", "World"])
        self.assertIn("Maghreb & Mashriq", tax["tier2_all"])
        self.assertIn("Raï", tax["tier3_all"])

    def test_rejects_genre_mapped_twice(self):
        bad = {"groups": [dict(TAXONOMY["groups"][0]), {"tier1": "House", "from": ["Techno"],
                                                        "tier2": {"Tech House": ""}, "tier3": []}]}
        path = Path(tempfile.mkdtemp()) / "t.json"
        path.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            rbtag.load_taxonomy(str(path))

    def test_rejects_tier3_repeating_tier2(self):
        bad = {"groups": [{"tier1": "Techno", "from": ["Techno"],
                           "tier2": {"Dub Techno": "dub"}, "tier3": ["Dub Techno"]}]}
        path = Path(tempfile.mkdtemp()) / "t.json"
        path.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            rbtag.load_taxonomy(str(path))

    def test_family_name_is_its_own_source(self):
        # a library that already carries the family names must still map, so re-runs work
        tax = rbtag.load_taxonomy(write_taxonomy())
        self.assertEqual(tax["from"]["Techno"], "Techno")
        self.assertEqual(tax["from"]["World"], "World")

    def test_rejects_family_claimed_by_another_group(self):
        bad = {"groups": [{"tier1": "Techno", "from": ["Techno", "World"],
                           "tier2": {"Dub Techno": "dub"}, "tier3": []},
                          {"tier1": "World", "from": ["World"],
                           "tier2": {"Maghreb": "x"}, "tier3": []}]}
        path = Path(tempfile.mkdtemp()) / "t.json"
        path.write_text(json.dumps(bad))
        with self.assertRaises(ValueError):
            rbtag.load_taxonomy(str(path))


class TestValidation(unittest.TestCase):
    def setUp(self):
        self.tax = rbtag.load_taxonomy(write_taxonomy())

    def test_accepts_a_clean_verdict(self):
        self.assertEqual(rbtag.validate_verdict(verdict(), self.tax), "")

    def test_rejects_unknown_tier2(self):
        bad = verdict(tier2="Neurofunk")
        self.assertIn("vocabulary", rbtag.validate_verdict(bad, self.tax))

    def test_rejects_tier3_that_is_a_tier2_name(self):
        bad = verdict(tier3="Hard Techno")
        self.assertIn("repeats a tier2", rbtag.validate_verdict(bad, self.tax))

    def test_rejects_a_case_duplicate_of_a_niche(self):
        bad = verdict(tier3="PROPOSE: hypnotic tool")
        self.assertIn("case-duplicates", rbtag.validate_verdict(bad, self.tax))

    def test_allows_a_proposed_niche(self):
        self.assertEqual(rbtag.validate_verdict(verdict(tier3="PROPOSE: Tekno / Free Party"), self.tax), "")


class TestNormalisation(unittest.TestCase):
    def setUp(self):
        self.tax = rbtag.load_taxonomy(write_taxonomy())

    def test_reports_missing_and_unknown_tracks(self):
        tracks = {"1": track("1"), "2": track("2")}
        out, problems, _, _ = rbtag.normalise_verdicts({"1": verdict(), "9": verdict()}, tracks, self.tax)
        self.assertEqual(set(out), {"1"})
        self.assertTrue(any("unknown track id" in p for p in problems))
        self.assertTrue(any("without a verdict" in p for p in problems))

    def test_proposal_is_cleaned_and_merged(self):
        tracks = {"1": track("1", genre="World"), "2": track("2", genre="World")}
        raw = {"1": verdict("World", "Maghreb & Mashriq", "PROPOSE: Rai Club"),
               "2": verdict("World", "Maghreb & Mashriq", "PROPOSE: Rai Club")}
        out, problems, _, _ = rbtag.normalise_verdicts(
            raw, tracks, self.tax, merges={"Rai Club": "Raï"})
        self.assertEqual([], problems)
        self.assertEqual({out["1"]["tier3"], out["2"]["tier3"]}, {"Raï"})

    def test_album_majority_settles_a_release(self):
        tracks = {"1": track("1", album="LP"), "2": track("2", album="LP"),
                  "3": track("3", album="LP"), "4": track("4", album="LP")}
        raw = {"1": verdict(tier2="Hard Techno"), "2": verdict(tier2="Hard Techno"),
               "3": verdict(tier2="Hard Techno"), "4": verdict(tier2="Raw / Deep / Hypnotic")}
        out, _, _, fixed = rbtag.normalise_verdicts(raw, tracks, self.tax)
        self.assertEqual(out["4"]["tier2"], "Hard Techno")
        self.assertEqual(fixed, 1)

    def test_moving_family_keeps_the_target_wording_without_warning(self):
        tracks = {"1": track("1", genre="World")}
        raw = {"1": verdict("Techno", "Raw / Deep / Hypnotic")}
        out, problems, warnings, _ = rbtag.normalise_verdicts(raw, tracks, self.tax)
        self.assertEqual([], problems)
        self.assertEqual([], warnings)
        self.assertTrue(out["1"]["moved"])
        self.assertEqual(out["1"]["was"], "World")

    def test_staying_in_family_with_foreign_wording_warns(self):
        tracks = {"1": track("1", genre="Techno")}
        raw = {"1": verdict("Techno", "Maghreb & Mashriq")}
        _, problems, warnings, _ = rbtag.normalise_verdicts(raw, tracks, self.tax)
        self.assertEqual([], problems)
        self.assertEqual(len(warnings), 1)


class TestLastfmTags(unittest.TestCase):
    def test_parse_top_tags_sorts_and_caps(self):
        payload = {"toptags": {"tag": [
            {"name": "techno", "count": "40"},
            {"name": "Hardgroove", "count": "90"},
            {"name": "acid", "count": "10"},
        ]}}
        tags = rbtag.parse_top_tags(payload, limit=2)
        self.assertEqual([t["name"] for t in tags], ["Hardgroove", "techno"])
        self.assertEqual(tags[0]["count"], 90)

    def test_parse_top_tags_accepts_a_single_tag_object(self):
        payload = {"toptags": {"tag": {"name": "ambient", "count": "100"}}}
        self.assertEqual(rbtag.parse_top_tags(payload), [{"name": "ambient", "count": 100}])

    def test_parse_top_tags_unknown_artist_is_empty(self):
        self.assertEqual(rbtag.parse_top_tags({"error": 6, "message": "not found"}), [])

    def test_attach_tags_matches_artist_case_and_spacing(self):
        tracks = {
            "1": {"artist": "  Bonobo "},
            "2": {"artist": "Nobody"},
        }
        cache = {"artists": {
            rbtag.lastfm_key("Bonobo"): {
                "artist": "Bonobo", "tags": [{"name": "downtempo", "count": 100}],
            },
        }}
        tagged = rbtag.attach_tags(tracks, cache)
        self.assertEqual(tagged, 1)
        self.assertEqual(tracks["1"]["lastfm"]["tags"][0]["name"], "downtempo")
        self.assertEqual(tracks["2"]["lastfm"], {"artist": "", "tags": []})

    def test_cache_round_trip_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lastfm_cache.json"
            self.assertEqual(rbtag.load_cache(path), {"artists": {}, "tracks": {}})
            rbtag.save_cache(path, {"artists": {"a": {"artist": "A", "tags": []}}, "tracks": {}})
            self.assertIn("a", rbtag.load_cache(path)["artists"])
            path.write_text("{not json")
            self.assertEqual(rbtag.load_cache(path), {"artists": {}, "tracks": {}})

    def test_lastfm_key_collapses_whitespace(self):
        self.assertEqual(rbtag.lastfm_key("  Frank   & Tony "), "frank & tony")

    def test_dotenv_value_reads_quoted_and_ignores_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text('# local\nOTHER=1\nLASTFM_API_KEY="abc123"\n')
            self.assertEqual(rbtag.dotenv_value(path, "LASTFM_API_KEY"), "abc123")
            self.assertIsNone(rbtag.dotenv_value(path, "MISSING"))
            self.assertIsNone(rbtag.dotenv_value(Path(tmp) / "absent", "LASTFM_API_KEY"))

    def test_track_key_normalises_both_sides(self):
        self.assertEqual(rbtag.track_key(" Massive  Attack ", " Teardrop "),
                         "massive attack\tteardrop")

    def test_attach_tags_adds_track_tags_when_requested(self):
        tracks = {
            "1": {"artist": "Massive Attack", "title": "Teardrop"},
            "2": {"artist": "Nobody", "title": "Nothing"},
        }
        cache = {
            "artists": {rbtag.lastfm_key("Massive Attack"): {
                "artist": "Massive Attack", "tags": [{"name": "trip-hop", "count": 100}]}},
            "tracks": {rbtag.track_key("Massive Attack", "Teardrop"): {
                "artist": "Massive Attack", "title": "Teardrop",
                "tags": [{"name": "chillout", "count": 70}]}},
        }
        rbtag.attach_tags(tracks, cache, with_track_tags=True)
        self.assertEqual(tracks["1"]["lastfm"]["track"]["tags"][0]["name"], "chillout")
        self.assertEqual(tracks["2"]["lastfm"]["track"]["tags"], [])

    def test_attach_tags_omits_track_tags_by_default(self):
        tracks = {"1": {"artist": "Massive Attack", "title": "Teardrop"}}
        cache = {"artists": {}, "tracks": {}}
        rbtag.attach_tags(tracks, cache)
        self.assertNotIn("track", tracks["1"]["lastfm"])

    def test_load_cache_accepts_artist_only_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lastfm_cache.json"
            path.write_text(json.dumps({"artists": {"a": {"artist": "A", "tags": []}}}))
            cache = rbtag.load_cache(path)
            self.assertIn("a", cache["artists"])
            self.assertEqual(cache["tracks"], {})

    def test_family_groups_keeps_unmapped_genres(self):
        tax = {"from": {"Techno": "Techno"}, "groups": [],
               "menu": {"Techno": {"tier2": {"A": "a"}, "tier3": ["B"]}}}
        tracks = {"1": {"genre": "Techno"}, "2": {"genre": "Junk"}}
        groups = rbtag.family_groups(tracks, tax)
        self.assertEqual(len(groups["Techno"]), 1)
        self.assertEqual(len(groups["Unmapped"]), 1)

    def test_unmapped_slice_menu_is_the_union(self):
        tax = {"from": {}, "menu": {}, "groups": [
            {"tier2": {"A": "a"}, "tier3": ["B"]},
            {"tier2": {"C": "c"}, "tier3": ["D"]},
        ]}
        menu, tier3 = rbtag.slice_menu(tax, rbtag.UNMAPPED)
        self.assertEqual(set(menu), {"A", "C"})
        self.assertEqual(set(tier3), {"B", "D"})


try:
    import sqlalchemy
except ImportError:
    sqlalchemy = None


@unittest.skipUnless(sqlalchemy, "sqlalchemy not installed")
class TestRekeyTable(unittest.TestCase):
    GENRE_COLUMNS = ("ID", "Name", "UUID", "rb_data_status", "rb_local_data_status", "rb_local_deleted",
                     "rb_local_synced", "usn", "rb_local_usn", "created_at", "updated_at")

    def setUp(self):
        self.engine = sqlalchemy.create_engine("sqlite://")
        with self.engine.begin() as con:
            con.exec_driver_sql(f"create table djmdGenre ({','.join(self.GENRE_COLUMNS)})")
            con.exec_driver_sql("create table djmdContent (ID, GenreID)")
            con.exec_driver_sql("insert into djmdGenre (ID, Name, UUID) values ('a-uuid', 'House', 'u')")
            con.exec_driver_sql("insert into djmdContent values ('1', 'a-uuid')")

    def rows(self, sql):
        with self.engine.connect() as con:
            return con.exec_driver_sql(sql).fetchall()

    def test_rekeys_genre_and_repoints_tracks(self):
        with self.engine.connect() as con:
            rbtag.rekey_table(con, "djmdGenre", [("a-uuid", "House")], set())
            con.commit()
        [(new_id, name)] = self.rows("select ID, Name from djmdGenre")
        self.assertTrue(new_id.isdigit())
        self.assertEqual(name, "House")
        self.assertEqual(self.rows("select GenreID from djmdContent"), [(new_id,)])

    def test_failure_midway_leaves_library_unchanged(self):
        with self.engine.connect() as con:
            con.exec_driver_sql("drop table djmdContent")
            with self.assertRaises(sqlalchemy.exc.OperationalError):
                rbtag.rekey_table(con, "djmdGenre", [("a-uuid", "House")], set())
        self.assertEqual(self.rows("select ID from djmdGenre"), [("a-uuid",)])


@unittest.skipUnless(sqlalchemy, "sqlalchemy not installed")
class TestBuildTagColumns(unittest.TestCase):
    def test_a_name_listed_by_two_families_becomes_one_tag(self):
        tax = {"groups": [{"tier2": {"Shared": "", "Only A": ""}, "tier3": ["Niche"]},
                          {"tier2": {"Shared": ""}, "tier3": ["Niche"]}]}
        results = {"1": verdict(tier2="Shared", tier3="Niche"), "2": verdict(tier2="Only A")}
        engine = sqlalchemy.create_engine("sqlite://")
        with engine.connect() as con:
            con.exec_driver_sql("create table djmdMyTag (ID,Seq,Name,Attribute,ParentID,UUID,rb_data_status,"
                                "rb_local_data_status,rb_local_deleted,rb_local_synced,usn,rb_local_usn,"
                                "created_at,updated_at)")
            con.exec_driver_sql("insert into djmdMyTag (ID,Seq,Name,Attribute,ParentID) values ('9',1,'Genre',1,'root')")
            ctx = {"used": set(), "now": "now", "usn": 1}
            tag_id = rbtag.build_tag_columns(con, results, tax, ctx)
            tags = con.exec_driver_sql("select ID, Name from djmdMyTag where Attribute=0").fetchall()
        self.assertEqual(sorted(name for _, name in tags), ["Niche", "Only A", "Shared"])
        self.assertEqual(tag_id[("tier2", "Shared")], next(i for i, name in tags if name == "Shared"))


if __name__ == "__main__":
    unittest.main()
