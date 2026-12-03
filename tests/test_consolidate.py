import warnings

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from building_height import PRIORITY, complete_heights, consolidate_heights, normalize_height_columns


def mk(**cols):
    n = len(next(iter(cols.values())))
    return gpd.GeoDataFrame(cols, geometry=[box(i, 0, i + 0.5, 0.5) for i in range(n)], crs="EPSG:4326")


def test_priority_order():
    assert PRIORITY.index("survey_nFloors") < PRIORITY.index("overture_height") < PRIORITY.index("gba_height")
    assert PRIORITY.index("overture_height") + 1 == PRIORITY.index("overture_nFloors")
    assert PRIORITY.index("osm_height") + 1 == PRIORITY.index("osm_nFloors") < PRIORITY.index("gba_height")
    assert PRIORITY[0] == "photo_height" and PRIORITY[-1] == "microsoft_height"


def test_rename_legacy_warns():
    g = mk(drone_height=[5.0, 6.0])
    with pytest.warns(UserWarning, match="drone_height -> photo_height"):
        out = normalize_height_columns(g)
    assert "photo_height" in out and "drone_height" not in out


def test_rename_merge_with_existing():
    g = mk(drone_height=[5.0, 6.0], photo_height=[np.nan, 9.0])
    with pytest.warns(UserWarning):
        out = normalize_height_columns(g)
    assert out["photo_height"].tolist() == [5.0, 9.0]


def test_best_source_wins_and_under_2m_invalid():
    g = mk(
        photo_height=[1.5, np.nan, np.nan, 10.0],
        gba_height=[8.0, 7.0, np.nan, 3.0],
        microsoft_height=[np.nan, np.nan, 1.9, 4.0],
    )
    out = consolidate_heights(g)
    assert out["height"].tolist()[:2] == [8.0, 7.0]
    assert out["heightSource"].tolist()[:2] == ["gba", "gba"]
    assert np.isnan(out["height"].iloc[2]) and pd.isna(out["heightSource"].iloc[2])
    assert out["height"].iloc[3] == 10.0 and out["heightSource"].iloc[3] == "photo"
    assert pd.isna(out["nFloors"].iloc[2])


def test_nFloorsSource_converted():
    g = mk(cadaster_nFloors=[3.0, np.nan], gba_height=[np.nan, 6.0])
    out = consolidate_heights(g)
    assert out["height"].iloc[0] == pytest.approx(3 * 2.9)
    assert out["heightSource"].iloc[0] == "cadaster"
    assert out["nFloors"].tolist() == [3, 2]
    assert out["nFloorsSource"].tolist() == ["cadaster", "height"]


def test_survey_before_gba_and_cadaster_floors_first():
    g = mk(survey_nFloors=[4.0], cadaster_nFloors=[2.0], gba_height=[30.0])
    out = consolidate_heights(g)
    assert out["nFloors"].iloc[0] == 2 and out["heightSource"].iloc[0] == "cadaster"


def test_min_one_floor():
    out = consolidate_heights(mk(gba_height=[2.1]))
    assert out["nFloors"].iloc[0] == 1


def test_default_floor_height_below_50():
    n = 49
    out = consolidate_heights(mk(cadaster_nFloors=[2.0] * n, survey_height=[8.0] * n))
    assert out.attrs["floor_height"] == 2.9 and out.attrs["floor_height_source"] == "default"


def test_median_floor_height_at_50():
    n = 50
    g = mk(cadaster_nFloors=[2.0] * n + [np.nan], survey_height=[8.0] * n + [np.nan], gba_height=[np.nan] * n + [12.0])
    out = consolidate_heights(g)
    assert out.attrs["floor_height"] == pytest.approx(4.0)
    assert out.attrs["floor_height_source"] == "median"
    assert out["nFloors"].iloc[-1] == 3


def test_user_floor_height():
    out = consolidate_heights(mk(gba_height=[9.0]), floor_height=3.0)
    assert out["nFloors"].iloc[0] == 3 and out.attrs["floor_height_source"] == "user"


def test_n_floors_beats_worse_height_per_building():
    g = mk(survey_nFloors=[5.0, np.nan], gba_height=[30.0, 6.0], osm_nFloors=[np.nan, 9.0])
    out = consolidate_heights(g)
    assert out["height"].iloc[0] == pytest.approx(5 * 2.9) and out["heightSource"].iloc[0] == "user_survey"
    assert out["heightSource"].iloc[1] == "osm" and out["height"].iloc[1] == pytest.approx(9 * 2.9)


def test_overture_osm_n_floors_priority_for_nFloors():
    g = mk(overture_nFloors=[3.0, 4.0], osm_nFloors=[7.0, np.nan], photo_height=[20.0, 20.0])
    out = consolidate_heights(g)
    assert out["nFloors"].tolist() == [3, 4] and out["nFloorsSource"].tolist() == ["overture"] * 2
    assert (out["heightSource"] == "photo").all()


def test_floor_height_stats_ignore_modelled_gba_microsoft():
    n = 60
    g = mk(cadaster_nFloors=[2.0] * n, gba_height=[20.0] * n, microsoft_height=[20.0] * n)
    out = consolidate_heights(g)
    assert out.attrs["floor_height_source"] == "default" and out.attrs["floor_height"] == 2.9
    assert out.attrs["floor_height_n"] == 0
    # A trusted measured height next to the count -> median used.
    g["survey_height"] = 8.0
    out = consolidate_heights(g)
    assert out.attrs["floor_height_source"] == "median" and out.attrs["floor_height"] == pytest.approx(4.0)
    assert out.attrs["floor_height_n"] == n


def test_overture_and_osm_pairs_estimate_the_floor_height():
    """Overture / OSM counts and heights are trusted: 60 buildings with both give the median floor height."""
    n = 60
    g = mk(overture_nFloors=[4.0] * n, overture_height=[12.0] * n, gba_height=[40.0] * n)
    out = consolidate_heights(g)
    assert out.attrs["floor_height_source"] == "median" and out.attrs["floor_height"] == pytest.approx(3.0)
    g = mk(osm_nFloors=[2.0] * n, overture_height=[7.0] * n)  # count from OSM, height from Overture
    out = consolidate_heights(g)
    assert out.attrs["floor_height"] == pytest.approx(3.5) and out.attrs["floor_height_n"] == n


def test_unlisted_own_prefix_is_listed_last_with_one_warning():
    """Priority comes only from the lists: an unlisted lidar_height goes last, as user_survey, with a warning."""
    g = mk(lidar_height=[9.0, 9.0], gba_height=[30.0, np.nan], survey_nFloors=[np.nan, np.nan])
    with pytest.warns(UserWarning, match="lidar_height.*not in height_priority") as rec:
        out = consolidate_heights(g)
    assert sum("lidar_height" in str(w.message) for w in rec) == 1
    assert out["height"].tolist() == [30.0, 9.0]          # gba (listed) beats the unlisted lidar column
    assert out["heightSource"].tolist() == ["gba", "user_survey"]
    assert out["heightColumn"].tolist() == ["gba_height", "lidar_height"]


def test_listing_the_own_column_chooses_its_rank_without_warning():
    g = mk(lidar_height=[9.0], gba_height=[30.0])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = consolidate_heights(g, height_priority=["lidar_height", "gba_height"])
    assert out["height"].iloc[0] == 9.0 and out["heightSource"].iloc[0] == "user_survey"
    out = consolidate_heights(g, height_priority=["lidar_height", "gba_height"], source_names={"lidar": "lidar"})
    assert out["heightSource"].iloc[0] == "lidar"


def test_unlisted_own_floor_count_is_a_count():
    g = mk(pisos_nFloors=[3.0], gba_height=[np.nan])
    with pytest.warns(UserWarning, match="pisos_nFloors"):
        out = consolidate_heights(g)
    assert out["nFloors"].iloc[0] == 3 and out["height"].iloc[0] == pytest.approx(3 * 2.9)
    assert out["nFloorsColumn"].iloc[0] == "pisos_nFloors" and out["nFloorsSource"].iloc[0] == "user_survey"


def test_legacy_snake_case_floor_counts_are_renamed():
    g = mk(lidar_n_floors=[3.0], cadaster_n_floors=[2.0])
    with pytest.warns(UserWarning, match="cadaster_n_floors -> cadaster_nFloors"):
        out = normalize_height_columns(g)
    assert "lidar_nFloors" in out and "cadaster_nFloors" in out and "cadaster_n_floors" not in out


def test_complete_heights_only_missing(monkeypatch, tmp_path):
    import building_height.consolidate as c

    seen = {}

    def fake(gdf, cache):
        seen["n"] = len(gdf)
        return pd.Series(7.0, index=gdf.index)

    monkeypatch.setattr(c, "_fetch_gba", fake)
    g = mk(photo_height=[10.0, np.nan, np.nan])
    out = complete_heights(g, sources=("gba",), cache_dir=tmp_path)
    assert seen["n"] == 2
    assert out["gba_height"].tolist()[1:] == [7.0, 7.0] and np.isnan(out["gba_height"].iloc[0])


def test_complete_heights_source_failure_warns(monkeypatch, tmp_path):
    import building_height.consolidate as c

    monkeypatch.setattr(c, "_fetch_gba", lambda g, d: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.warns(UserWarning, match="failed"):
        out = complete_heights(mk(a=[1]), sources=("gba",), cache_dir=tmp_path)
    assert "gba_height" in out


# -- user-defined priority lists -----------------------------------------------------------------
def test_custom_lists_decide_what_is_a_count():
    """Columns of n_floors_priority are floor counts; the others in height_priority are metres."""
    g = mk(altura_catastro=[12.0, np.nan, np.nan], pisos_catastro=[np.nan, 4.0, np.nan], altura_dron=[np.nan, 9.0, 7.5])
    out = consolidate_heights(
        g, floor_height=3.0,
        height_priority=["pisos_catastro", "altura_catastro", "altura_dron"],  # a count ranks first
        n_floors_priority=["pisos_catastro"],
    )
    assert out["height"].tolist() == [12.0, 12.0, 7.5]          # 4 floors * 3 m beats 9 m
    assert out["heightSource"].tolist() == ["user_survey"] * 3
    assert out["nFloors"].tolist() == [4, 4, 2]                # real count first, else height / floor height
    assert out["nFloorsSource"].tolist() == ["height", "user_survey", "height"]


def test_a_column_in_both_lists_is_ranked_and_converted():
    g = mk(survey_height=[np.nan, 6.0], mine_floors=[5.0, 5.0])
    out = consolidate_heights(g, floor_height=3.0, height_priority=["mine_floors", "survey_height"],
                              n_floors_priority=["mine_floors"])
    assert out["height"].tolist() == [15.0, 15.0] and out["heightSource"].tolist() == ["user_survey"] * 2


def test_height_priority_alone_keeps_the_default_floor_lists():
    g = mk(survey_nFloors=[3.0, np.nan], gba_height=[30.0, 8.0], cadaster_nFloors=[np.nan, np.nan])
    out = consolidate_heights(g, floor_height=3.0, height_priority=["survey_nFloors", "gba_height"])
    assert out["height"].tolist() == [9.0, 8.0] and out["nFloors"].tolist() == [3, 3]


def test_nFloors_missing_from_a_custom_n_floors_list_is_metres_and_warns():
    g = mk(foo_nFloors=[4.0], survey_height=[np.nan])
    with pytest.warns(UserWarning, match="treated as heights in metres"):
        out = consolidate_heights(g, floor_height=3.0, height_priority=["foo_nFloors", "survey_height"],
                                  n_floors_priority=["survey_nFloors"])
    assert out["height"].iloc[0] == 4.0  # 4 m, not 4 floors


def test_unknown_user_columns_warn():
    g = mk(photo_height=[5.0])
    with pytest.warns(UserWarning, match="not found"):
        consolidate_heights(g, height_priority=["photo_height", "typo_height"])


def test_custom_columns_feed_the_floor_height_statistics():
    n = 60
    g = mk(mine_floors=np.full(n, 4.0), mine_height=np.full(n, 14.0), gba_height=np.full(n, 40.0))
    out = consolidate_heights(g, height_priority=["mine_height", "mine_floors", "gba_height"],
                              n_floors_priority=["mine_floors"], good_heights=["mine_height"],
                              good_n_floors=["mine_floors"])
    assert out.attrs["floor_height_source"] == "median" and out.attrs["floor_height"] == pytest.approx(3.5)
    assert out.attrs["height_priority"][0] == "mine_height" and out.attrs["n_floors_priority"] == ["mine_floors"]


def test_priority_alias_still_works_but_not_with_height_priority():
    g = mk(photo_height=[5.0])
    assert consolidate_heights(g, priority=["photo_height"])["height"].iloc[0] == 5.0
    with pytest.raises(ValueError):
        consolidate_heights(g, priority=["photo_height"], height_priority=["photo_height"])


def test_heightColumn_and_nFloorsColumn_keep_the_column_names():
    g = mk(cadaster_nFloors=[3.0, np.nan], gba_height=[np.nan, 6.0])
    out = consolidate_heights(g)
    assert out["heightColumn"].tolist() == ["cadaster_nFloors", "gba_height"]
    assert out["nFloorsColumn"].tolist() == ["cadaster_nFloors", "height"]
    assert out["heightSource"].tolist() == ["cadaster", "gba"]
    assert out["nFloorsSource"].tolist() == ["cadaster", "height"]


def test_source_names_default_unknown_prefix_and_override():
    from building_height.consolidate import source_of

    assert [source_of(c) for c in ("survey_height", "photo_height", "gba_height", "lidar_height", "pisos_catastro")] == [
        "user_survey", "photo", "gba", "user_survey", "user_survey"]
    assert source_of("lidar_height", {"lidar": "vantor"}) == "vantor"
    assert source_of("lidar_height", {"lidar_height": "mylidar"}) == "mylidar"
    g = mk(lidar_height=[12.0, np.nan], pisos_catastro=[np.nan, 4.0])
    kw = dict(floor_height=3.0, height_priority=["lidar_height", "pisos_catastro"], n_floors_priority=["pisos_catastro"])
    assert consolidate_heights(g, **kw)["heightSource"].tolist() == ["user_survey", "user_survey"]
    out = consolidate_heights(g, source_names={"lidar_height": "lidar", "pisos_catastro": "cadaster"}, **kw)
    assert out["heightSource"].tolist() == ["lidar", "cadaster"]
    assert out["nFloorsSource"].tolist() == ["height", "cadaster"]
    assert out["heightColumn"].tolist() == ["lidar_height", "pisos_catastro"]
