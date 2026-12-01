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
    assert PRIORITY.index("survey_n_floors") < PRIORITY.index("overture_height") < PRIORITY.index("gba_height")
    assert PRIORITY.index("overture_height") + 1 == PRIORITY.index("overture_n_floors")
    assert PRIORITY.index("osm_height") + 1 == PRIORITY.index("osm_n_floors") < PRIORITY.index("gba_height")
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
    assert out["height_source"].tolist()[:2] == ["gba_height", "gba_height"]
    assert np.isnan(out["height"].iloc[2]) and pd.isna(out["height_source"].iloc[2])
    assert out["height"].iloc[3] == 10.0 and out["height_source"].iloc[3] == "photo_height"
    assert pd.isna(out["n_floors"].iloc[2])


def test_n_floors_source_converted():
    g = mk(cadaster_n_floors=[3.0, np.nan], gba_height=[np.nan, 6.0])
    out = consolidate_heights(g)
    assert out["height"].iloc[0] == pytest.approx(3 * 2.9)
    assert out["height_source"].iloc[0] == "cadaster_n_floors"
    assert out["n_floors"].tolist() == [3, 2]
    assert out["n_floors_source"].tolist() == ["cadaster_n_floors", "height"]


def test_survey_before_gba_and_cadaster_floors_first():
    g = mk(survey_n_floors=[4.0], cadaster_n_floors=[2.0], gba_height=[30.0])
    out = consolidate_heights(g)
    assert out["n_floors"].iloc[0] == 2 and out["height_source"].iloc[0] == "cadaster_n_floors"


def test_min_one_floor():
    out = consolidate_heights(mk(gba_height=[2.1]))
    assert out["n_floors"].iloc[0] == 1


def test_default_floor_height_below_50():
    n = 49
    out = consolidate_heights(mk(cadaster_n_floors=[2.0] * n, survey_height=[8.0] * n))
    assert out.attrs["floor_height"] == 2.9 and out.attrs["floor_height_source"] == "default"


def test_median_floor_height_at_50():
    n = 50
    g = mk(cadaster_n_floors=[2.0] * n + [np.nan], survey_height=[8.0] * n + [np.nan], gba_height=[np.nan] * n + [12.0])
    out = consolidate_heights(g)
    assert out.attrs["floor_height"] == pytest.approx(4.0)
    assert out.attrs["floor_height_source"] == "median"
    assert out["n_floors"].iloc[-1] == 3


def test_user_floor_height():
    out = consolidate_heights(mk(gba_height=[9.0]), floor_height=3.0)
    assert out["n_floors"].iloc[0] == 3 and out.attrs["floor_height_source"] == "user"


def test_n_floors_beats_worse_height_per_building():
    g = mk(survey_n_floors=[5.0, np.nan], gba_height=[30.0, 6.0], osm_n_floors=[np.nan, 9.0])
    out = consolidate_heights(g)
    assert out["height"].iloc[0] == pytest.approx(5 * 2.9) and out["height_source"].iloc[0] == "survey_n_floors"
    assert out["height_source"].iloc[1] == "osm_n_floors" and out["height"].iloc[1] == pytest.approx(9 * 2.9)


def test_overture_osm_n_floors_priority_for_n_floors():
    g = mk(overture_n_floors=[3.0, 4.0], osm_n_floors=[7.0, np.nan], photo_height=[20.0, 20.0])
    out = consolidate_heights(g)
    assert out["n_floors"].tolist() == [3, 4] and out["n_floors_source"].tolist() == ["overture_n_floors"] * 2
    assert (out["height_source"] == "photo_height").all()


def test_floor_height_stats_ignore_gba_microsoft_overture_osm():
    n = 60
    g = mk(
        cadaster_n_floors=[2.0] * n,
        gba_height=[20.0] * n,
        microsoft_height=[20.0] * n,
        overture_height=[20.0] * n,
        osm_height=[20.0] * n,
    )
    out = consolidate_heights(g)
    assert out.attrs["floor_height_source"] == "default" and out.attrs["floor_height"] == 2.9
    # Good heights present -> median used.
    g["survey_height"] = 8.0
    out = consolidate_heights(g)
    assert out.attrs["floor_height_source"] == "median" and out.attrs["floor_height"] == pytest.approx(4.0)
    assert out.attrs["floor_height_n"] == n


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
