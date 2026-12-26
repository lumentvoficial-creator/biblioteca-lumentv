import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import common
import sinopses_pt
import sync_cinemeta
import sync_epg
import sync_esportes
import sync_extras
import sync_imdb
import sync_lista_gratuita
import sync_open_meta
import sync_originais
import sync_vod


class BibliotecaTests(unittest.TestCase):
    def test_clean_episode_name_and_genres(self):
        self.assertEqual(
            sync_vod.clean_episode_name("D_P_A_ - Detetives do Prédio Azul S01E01", "DPA"),
            "",
        )
        self.assertEqual(
            sync_vod.clean_episode_name("Dark - S01E02 - Segredos", "Dark"),
            "Segredos",
        )
        self.assertEqual(
            sync_vod.clean_episode_name("1 Contra Todos", "1 Contra Todos"),
            "",
        )
        self.assertEqual(
            sync_vod.normalize_clean_genres(["Doramas Curtos", "Sci-Fi", "Nacionais", "Drama", "Oscar - 2025"]),
            ["Ficção Científica", "Drama"],
        )
        self.assertEqual(
            sync_open_meta.upgrade_https("http://commons.wikimedia.org/wiki/Logo.svg"),
            "https://commons.wikimedia.org/wiki/Logo.svg",
        )

    def test_imdb_genre_translation(self):
        self.assertEqual(
            sync_imdb.translate_genres("Action,Sci-Fi,Drama"),
            ["Ação", "Ficção Científica", "Drama"],
        )
        self.assertEqual(sync_imdb.translate_genres(r"\N"), [])

    def test_public_image_safety(self):
        cfg = {"url": "http://iptv.privado:8080", "user": "userabc", "password": "secret999"}
        self.assertFalse(common.is_safe_public_image_url("http://iptv.privado:8080/images/1.jpg", cfg))
        self.assertFalse(common.is_safe_public_image_url("https://cdn.site/userabc/1.jpg", cfg))
        self.assertTrue(common.is_safe_public_image_url("https://image.tmdb.org/t/p/w500/abc.jpg", cfg))

    def test_sync_vod_sharded_open_meta_and_cache_re_enrichment(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "data").mkdir()

            def fake_fetch(url, headers=None, timeout=20, retries=2, backoff_seconds=1.5):
                if "action=get_vod_categories" in url:
                    return [
                        {"category_id": "766", "category_name": "♦️ FILMES - LANÇAMENTOS"},
                        {"category_id": "752", "category_name": "♦️ FILMES - AÇÃO"},
                    ]
                if "action=get_series_categories" in url:
                    return [{"category_id": "789", "category_name": "Globoplay"}]
                if "action=get_vod_streams" in url:
                    return [
                        {
                            "stream_id": 101,
                            "name": "Cidade de Deus",
                            "category_id": "752",
                            "container_extension": "mp4",
                            "stream_icon": "https://image.tmdb.org/t/p/w500/cdd.jpg",
                        }
                    ]
                if "action=get_series&" in url or url.endswith("action=get_series"):
                    return [
                        {
                            "series_id": 201,
                            "name": "1 Contra Todos",
                            "category_id": "789",
                            "cover": "https://image.tmdb.org/t/p/w500/1ct.jpg",
                            "last_modified": "1700000000",
                        }
                    ]
                if "action=get_series_info" in url:
                    return {
                        "episodes": {
                            "1": [
                                {
                                    "id": 9001,
                                    "season": 1,
                                    "episode_num": 1,
                                    "title": "1 Contra Todos S01E01",
                                    "container_extension": "mp4",
                                    "info": {
                                        "duration_secs": 2400,
                                        "movie_image": "https://image.tmdb.org/t/p/w500/1ct.jpg",
                                    },
                                }
                            ]
                        }
                    }
                if "api.tvmaze.com/shows/37608" in url:
                    return {
                        "id": 37608,
                        "name": "1 Contra Todos",
                        "externals": {"imdb": "tt5822138", "thetvdb": 313540},
                        "rating": {"average": 8.2},
                        "genres": ["Drama", "Crime"],
                        "_embedded": {
                            "images": [
                                {
                                    "type": "background",
                                    "resolutions": {"original": {"url": "http://static.tvmaze.com/bg.jpg"}},
                                }
                            ],
                            "episodes": [
                                {
                                    "season": 1,
                                    "number": 1,
                                    "name": "A Justiça É Cega",
                                    "airdate": "2016-06-20",
                                    "runtime": 45,
                                    "summary": "<p>Cadu é preso injustamente.</p>",
                                    "image": {
                                        "medium": "https://static.tvmaze.com/ep1_m.jpg",
                                        "original": "https://static.tvmaze.com/ep1_o.jpg",
                                    },
                                }
                            ],
                        },
                    }
                return None

            fake_imdb = {
                "movie:cidadededeus": {"imdbId": "tt0317248", "year": 2002, "genres": ["Crime", "Drama"], "rating": 8.6, "votes": 100000},
                "series:1contratodos": {"imdbId": "tt5822138", "year": 2016, "genres": ["Crime", "Drama"], "rating": 7.8, "votes": 3000},
            }
            fake_wd = {
                "tt0317248": {
                    "imdbId": "tt0317248",
                    "ptwiki": "Cidade de Deus (filme)",
                    "year": 2002,
                    "logo": "https://commons.wikimedia.org/wiki/Special:FilePath/cdd.png",
                    "genres": ["Drama"],
                },
                "tt5822138": {
                    "imdbId": "tt5822138",
                    "ptwiki": "1 Contra Todos",
                    "tvmazeId": "37608",
                    "tvdbId": "313540",
                    "year": 2016,
                    "logo": "",
                    "genres": ["Drama"],
                },
            }
            fake_wiki = {
                "Cidade de Deus (filme)": "Sinopse em portugues de Cidade de Deus.",
                "1 Contra Todos": "Sinopse em portugues de 1 Contra Todos.",
            }

            fake_plat_idx = {
                "netflix": {"imdb": {"tt0317248"}, "titles": set()},
                "globoplay": {"imdb": set(), "titles": {"1 contra todos"}},
                "apple_tv": {"imdb": set(), "titles": set()},
                "prime_video": {"imdb": set(), "titles": set()},
                "disney_plus": {"imdb": set(), "titles": set()},
                "max": {"imdb": set(), "titles": set()},
                "paramount_plus": {"imdb": set(), "titles": set()},
                "crunchyroll": {"imdb": set(), "titles": set()},
            }
            fake_trending = [
                {
                    "nome": "Cidade de Deus",
                    "titleKey": "cidadededeus",
                    "imdbId": "tt0317248",
                    "contentType": "movie",
                    "year": 2002,
                    "rating": 8.6,
                }
            ]

            env = {
                "XTREAM_URL": "http://xtream.priv:8080",
                "XTREAM_USER": "secreto_user",
                "XTREAM_PASS": "secreta_senha",
                "PUBLIC_METADATA_ONLY": "true",
                "USE_IMDB_DATASET": "true",
                "USE_WIKIDATA_BATCH": "true",
                "USE_EXTRAS": "true",
                "MAX_EXTERNAL_LOOKUPS": "0",
            }
            with patch.dict(os.environ, env, clear=False), \
                 patch.object(common, "get_project_root", return_value=tmp_root), \
                 patch.object(common, "fetch_json", side_effect=fake_fetch), \
                 patch.object(sync_imdb, "build_imdb_lookup", return_value=fake_imdb), \
                 patch.object(sync_open_meta, "query_wikidata_sparql_by_imdb", return_value=fake_wd), \
                 patch.object(sync_open_meta, "fetch_wikipedia_pt_summaries", return_value=fake_wiki), \
                 patch.object(sync_extras, "fetch_platform_indexes", return_value=fake_plat_idx), \
                 patch.object(sync_extras, "fetch_trending_catalog", return_value=fake_trending), \
                 patch.object(sync_extras, "batch_fetch_filmow_reviews", return_value={"movie:cidadededeus|2002": [{"author": "Caio", "source": "Filmow", "lang": "pt", "rating": 9.0, "text": "Obra-prima do cinema nacional."}]}):
                rc = sync_vod.main()
                self.assertEqual(rc, 0)

            shard_c = json.loads((tmp_root / "data" / "filmes" / "c.json").read_text(encoding="utf-8"))
            movie = shard_c["items"][0]
            self.assertEqual(movie["summary"], "Sinopse em portugues de Cidade de Deus.")
            self.assertEqual(movie["year"], 2002)
            self.assertEqual(movie["image"]["logo"], "https://commons.wikimedia.org/wiki/Special:FilePath/cdd.png")
            self.assertEqual(movie["platforms"], ["netflix"])

            shard_1 = json.loads((tmp_root / "data" / "series" / "0_9.json").read_text(encoding="utf-8"))
            ser = shard_1["items"][0]
            self.assertEqual(ser["summary"], "Sinopse em portugues de 1 Contra Todos.")
            self.assertEqual(ser["image"]["backdrop"], "https://static.tvmaze.com/bg.jpg")
            self.assertEqual(ser["platforms"], ["globoplay"])
            ep1 = ser["seasons"][0]["episodes"][0]
            self.assertEqual(ep1["name"], "A Justiça É Cega")
            self.assertEqual(ep1["summary"], "Cadu é preso injustamente.")
            self.assertEqual(ep1["image"]["frameMedium"], "https://static.tvmaze.com/ep1_m.jpg")

            orig = json.loads((tmp_root / "data" / "originais.json").read_text(encoding="utf-8"))
            sec_ids = [s["id"] for s in orig["sections"]]
            self.assertEqual(sec_ids, ["netflix", "globoplay"])
            self.assertEqual(orig["sections"][0]["title"], "Original Netflix")

            em_alta = json.loads((tmp_root / "data" / "em_alta.json").read_text(encoding="utf-8"))
            self.assertEqual(em_alta["items"][0]["nome"], "Cidade de Deus")

    def test_movie_cache_preserves_backdrop_logo_and_pt_summary_without_year(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            filmes_dir = tmp_root / "data" / "filmes"
            filmes_dir.mkdir(parents=True)
            cached_doc = {
                "updatedAt": 1700000000,
                "bucket": "d",
                "count": 1,
                "items": [
                    {
                        "key": "duna|2021",
                        "contentType": "movie",
                        "title": "Duna",
                        "year": 2021,
                        "rating": 8.0,
                        "imdbId": "tt1160419",
                        "ptwiki": "",
                        "genres": ["Ficção Científica"],
                        "categories": ["SCI-FI"],
                        "tags": [],
                        "summary": "Sinopse ja traduzida para portugues.",
                        "image": {
                            "poster": "https://img.test/p.jpg",
                            "backdrop": "https://img.test/bg.jpg",
                            "logo": "https://img.test/logo.png",
                        },
                    }
                ],
            }
            (filmes_dir / "d.json").write_text(json.dumps(cached_doc), encoding="utf-8")

            cached = sync_vod.load_existing_shards(filmes_dir)
            self.assertIn("duna", cached)
            consolidated = [
                {
                    "key": "duna",
                    "titleKey": "duna",
                    "title": "Duna",
                    "year": None,
                    "rating": None,
                    "genres": [],
                    "categories": ["SCI-FI"],
                    "tags": [],
                    "poster": "",
                    "streams": [],
                }
            ]
            cm_map = {("movie", "tt1160419"): {"description": "English description from Cinemeta.", "genres": ["Sci-Fi"]}}
            res = sync_vod.enrich_movies(
                consolidated=consolidated,
                cached_movies=cached,
                imdb_lookup={},
                wikidata_by_imdb={},
                wiki_summaries={},
                wiki_direct_summaries={},
                discovered_imdb={},
                cinemeta_map=cm_map,
                config={},
                trakt_client_id="",
                fanart_api_key="",
                public_only=True,
                max_external_lookups=0,
            )
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["key"], "duna|2021")
            self.assertEqual(res[0]["image"]["backdrop"], "https://img.test/bg.jpg")
            self.assertEqual(res[0]["image"]["logo"], "https://img.test/logo.png")
            self.assertEqual(res[0]["summary"], "Sinopse ja traduzida para portugues.")

    def test_epg_normalization_and_esportes_multiday_results(self):
        self.assertEqual(sync_epg.normalize_channel_key("São Paulo/SP  Globo HD ³"), "globo")
        self.assertEqual(sync_epg.normalize_channel_key("Premiere 2 FHD [Alter]"), "premiere2")
        ts = sync_epg.parse_xmltv_time("20261216140000 -0300")
        self.assertIsNotNone(ts)

        now = datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc)
        scoreboard = {
            "events": [
                {
                    "id": "e_live",
                    "date": "2026-12-16T16:30Z",
                    "competitions": [
                        {
                            "id": "e_live",
                            "date": "2026-12-16T16:30Z",
                            "status": {"displayClock": "35'", "type": {"state": "in"}},
                            "venue": {"fullName": "Maracanã"},
                            "broadcasts": [{"names": ["Premiere", "SporTV"]}],
                            "competitors": [
                                {"homeAway": "home", "score": "1", "team": {"displayName": "Flamengo", "logo": "https://a/f.png"}},
                                {"homeAway": "away", "score": "0", "team": {"displayName": "Palmeiras", "logo": "https://a/p.png"}},
                            ],
                        }
                    ],
                },
                {
                    "id": "e_post",
                    "date": "2026-12-16T01:00Z",
                    "competitions": [
                        {
                            "id": "e_post",
                            "date": "2026-12-16T01:00Z",
                            "status": {"type": {"state": "post", "shortDetail": "F"}},
                            "competitors": [
                                {"homeAway": "home", "score": "2", "team": {"displayName": "Corinthians"}},
                                {"homeAway": "away", "score": "2", "team": {"displayName": "São Paulo"}},
                            ],
                        }
                    ],
                },
                {
                    "id": "e_next",
                    "date": "2026-12-17T21:00Z",
                    "competitions": [
                        {
                            "id": "e_next",
                            "date": "2026-12-17T21:00Z",
                            "status": {"type": {"state": "pre"}},
                            "competitors": [
                                {"homeAway": "home", "score": "0", "team": {"displayName": "Grêmio"}},
                                {"homeAway": "away", "score": "0", "team": {"displayName": "Internacional"}},
                            ],
                        }
                    ],
                },
            ]
        }
        live, today, nxt, post = sync_esportes.parse_league_events(
            scoreboard, "Futebol", "Brasileirão Série A", [], now, True
        )
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["venue"], "Maracanã")
        self.assertEqual(len(today), 0)
        self.assertEqual(len(nxt), 1)
        self.assertEqual(nxt[0]["homeTeam"]["name"], "Grêmio")
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0]["status"], "FINAL")

    def test_lista_gratuita_parsing_filtering_and_backup_grouping(self):
        sample_m3u = "\n".join(
            [
                "#EXTM3U",
                '#EXTINF:-1 tvg-id="GloboSP.br" tvg-logo="http://img.test/g.png" group-title="General",TV Globo Sao Paulo (720p)',
                "https://cdn1.test/globo.m3u8",
                '#EXTINF:-1 group-title="General",TV Globo Sao Paulo (1080p)',
                "https://cdn2.test/globo_fhd.m3u8",
                '#EXTINF:-1 group-title="General",Canal Geo [Geo-blocked]',
                "https://cdn1.test/geo.m3u8",
                '#EXTINF:-1 group-title="General",Canal IP Ruim',
                "http://79.127.238.228:14551",
                '#EXTINF:-1 group-title="Movies",Pluto TV Cine Sucessos',
                "https://jmp2.uk/plu-123.m3u8",
            ]
        )
        parsed = sync_lista_gratuita.parse_m3u_entries(sample_m3u, "test-src")
        self.assertEqual(len(parsed), 3)
        verified = [{**p, "ok": True, "status": 200} for p in parsed]
        open_chs, pluto_chs = sync_lista_gratuita.build_curated_channels(verified, {}, max_backups_per_channel=2)
        self.assertEqual(len(open_chs), 1)
        self.assertEqual(open_chs[0]["name"], "TV Globo Sao Paulo")
        self.assertEqual(open_chs[0]["group"], "Canais Abertos")
        self.assertEqual(open_chs[0]["logo"], "https://img.test/g.png")
        self.assertEqual(len(open_chs[0]["streams"]), 2)
        self.assertEqual(open_chs[0]["streams"][0]["quality"], "FHD")
        self.assertEqual(len(pluto_chs), 1)
        m3u_out = sync_lista_gratuita.format_m3u(open_chs, "Teste", "https://epg.test/epg.xml")
        self.assertIn("TV Globo Sao Paulo FHD", m3u_out)
        self.assertIn("TV Globo Sao Paulo HD", m3u_out)

    def test_reviews_collection_and_portuguese_translation(self):
        fake_tmdb = {
            "results": [
                {
                    "author": "Ana Critica",
                    "author_details": {"rating": 9.0},
                    "content": "<b>Filme excelente!</b> Confira em https://site.test/x.",
                }
            ]
        }
        fake_trakt = [
            {"spoiler": True, "comment": "Ele morre no final!", "user": {"username": "sp"}},
            {
                "spoiler": False,
                "comment": "Amazing cinematography and gripping pacing from start to finish.",
                "user": {"username": "john"},
                "user_stats": {"rating": 8},
            },
        ]
        with patch.object(common, "fetch_json", side_effect=[fake_tmdb, {"results": []}]):
            revs_tmdb = sync_extras.fetch_tmdb_reviews(598, "key123", "movie")
        self.assertEqual(len(revs_tmdb), 1)
        self.assertEqual(revs_tmdb[0]["source"], "TMDB")
        self.assertEqual(revs_tmdb[0]["lang"], "pt")
        self.assertEqual(revs_tmdb[0]["rating"], 9.0)
        self.assertNotIn("https://", revs_tmdb[0]["text"])

        with patch.object(common, "fetch_json", return_value=fake_trakt):
            revs_trakt = sync_extras.fetch_trakt_comments("tt0317248", "cid", "movie")
        self.assertEqual(len(revs_trakt), 1)
        self.assertEqual(revs_trakt[0]["author"], "john")
        self.assertEqual(revs_trakt[0]["lang"], "en")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "data" / "filmes").mkdir(parents=True)
            (tmp_root / "data" / "series").mkdir(parents=True)
            (tmp_root / "data" / "traducoes").mkdir(parents=True)
            shard = {
                "updatedAt": 1700000000,
                "bucket": "c",
                "count": 1,
                "items": [
                    {
                        "key": "cidadededeus|2002",
                        "title": "Cidade de Deus",
                        "year": 2002,
                        "imdbId": "tt0317248",
                        "summary": "Um jovem fotografo cresce na periferia e registra a violencia ao redor.",
                        "reviews": revs_trakt,
                    }
                ],
            }
            (tmp_root / "data" / "filmes" / "c.json").write_text(json.dumps(shard), encoding="utf-8")
            (tmp_root / "data" / "manifest.json").write_text(json.dumps({"updatedAt": 1700000000}), encoding="utf-8")

            def fake_tradutor(frases):
                return ["Fotografia incrivel e ritmo envolvente do comeco ao fim." for _ in frases]

            with patch.object(common, "get_project_root", return_value=tmp_root), \
                 patch.object(sinopses_pt, "carregar_tradutor", return_value=fake_tradutor):
                rc = sinopses_pt.main()
                self.assertEqual(rc, 0)
            updated = json.loads((tmp_root / "data" / "filmes" / "c.json").read_text(encoding="utf-8"))
            rev_out = updated["items"][0]["reviews"][0]
            self.assertEqual(rev_out["lang"], "pt")
            self.assertIn("Fotografia incrivel", rev_out["text"])

        # Test Filmow HTML + JSON-LD parsing without spoilers
        sample_filmow = """
        <script type="application/ld+json">{"@type":"Movie","name":"Duna","datePublished":"2021-10-21"}</script>
        <div class="comment-header"><a class="comment-author">Joao</a>
        <div title="Nota: 4.5 estrelas"></div>
        <div class="comment-text mw-100"><p>Visual impressionante e trilha sonora fantastica.<div class="spoilerHidden"><div class="spoiler">Morre no fim</div></div></p></div>
        <div class="comment-edit-textarea"></div>
        """
        ok, revs_fw = sync_extras.parse_filmow_reviews_from_html(sample_filmow, "Duna", "movie", 2021)
        self.assertTrue(ok)
        self.assertEqual(len(revs_fw), 1)
        self.assertEqual(revs_fw[0]["source"], "Filmow")
        self.assertEqual(revs_fw[0]["rating"], 9.0)
        self.assertNotIn("Morre no fim", revs_fw[0]["text"])

        # Wrong year should reject remake mismatch
        ok_bad, _ = sync_extras.parse_filmow_reviews_from_html(sample_filmow, "Duna", "movie", 1984)
        self.assertFalse(ok_bad)

    def test_sync_originais_v2_precision_and_famous(self):
        itens = [
            {
                "key": "strangerthings",
                "contentType": "series",
                "title": "Stranger Things",
                "year": 2016,
                "imdbId": "tt4574334",
                "categories": ["Netflix"],
            },
            {
                "key": "bladerunner2049|2017",
                "contentType": "movie",
                "title": "Blade Runner 2049",
                "year": 2017,
                "imdbId": "tt1856101",
                "categories": ["Ficção Científica"],
            },
            {
                "key": "breakingbad",
                "contentType": "series",
                "title": "Breaking Bad",
                "year": 2008,
                "imdbId": "tt0903747",
                "categories": ["Netflix"],
            },
        ]
        lig = {
            "tt4574334": {"449": {"Q907311"}, "750": set(), "272": set(), "nome": {"strangerthings"}},
            "tt1856101": {"449": set(), "750": {"Q907311", "Q134556"}, "272": {"Q134556"}, "nome": {"bladerunner2049"}},
            "tt0903747": {"449": {"Q294660"}, "750": set(), "272": set(), "nome": {"breakingbad"}},
        }
        votos = {"tt4574334": 1500000, "tt1856101": 700000, "tt0903747": 2200000}
        doc = sync_originais.montar(itens, lig, {}, votos, 1798111853)
        self.assertEqual(doc["version"], 2)
        nf = next(s for s in doc["sections"] if s["id"] == "netflix")
        self.assertTrue(nf["logo"].startswith("https://"))
        orig_keys = {x["key"] for x in nf["items"]}
        fam_keys = {x["key"] for x in nf["famous"]}
        self.assertIn("strangerthings", orig_keys)
        self.assertNotIn("bladerunner2049|2017", orig_keys)
        self.assertIn("breakingbad", fam_keys)
        self.assertNotIn("breakingbad", orig_keys)


    def test_cinemeta_subtitle_fallback_review_cache_and_foreign_m3u_filter(self):
        with patch.object(
            common,
            "fetch_json",
            side_effect=[
                {"metas": []},
                {"metas": [{"id": "tt0080684", "name": "Star Wars"}]},
            ],
        ):
            hit = sync_cinemeta.search_cinemeta("movie", "Star Wars: A Vingança")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["id"], "tt0080684")

        cleaned = sync_extras.clean_review_text("www. siteexemplo. com. br Otima producao brasileira com fotografia incrivel.")
        self.assertNotIn("www.", cleaned)
        self.assertIn("Otima producao brasileira", cleaned)

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            (data_dir / "traducoes").mkdir(parents=True)
            movies = [{"key": "obscuro|2024", "contentType": "movie", "title": "Obscuro", "year": 2024, "categories": []}]
            with patch.object(sync_extras, "batch_fetch_filmow_reviews", return_value={}) as fw_mock:
                added1 = sync_vod.attach_open_reviews(movies, [], max_lookups=10, data_dir=data_dir)
                added2 = sync_vod.attach_open_reviews(movies, [], max_lookups=10, data_dir=data_dir)
            self.assertEqual(added1, 0)
            self.assertEqual(added2, 0)
            self.assertEqual(fw_mock.call_count, 1)

        m3u = "\n".join(
            [
                "#EXTM3U",
                '#EXTINF:-1 tvg-id="TELE6.bo@SD" group-title="General",TELE 6',
                "https://cdn.test/bo.m3u8",
                '#EXTINF:-1 tvg-id="TVCultura.br" group-title="General",TV Cultura',
                "https://cdn.test/cultura.m3u8",
            ]
        )
        parsed = sync_lista_gratuita.parse_m3u_entries(m3u, "test")
        self.assertEqual([x["name"] for x in parsed], ["TV Cultura"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
