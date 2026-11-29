"""Build the cached course requirement graph from already scraped data.

Standalone: `python build_graph.py` reads scraped_data/ and website/static/csv_files/course_df.csv and writes
website/static/pandas_df/requirement_graph.json. It never scrapes anything.
"""
import glob
import json
import os
import re

import pandas as pd

from website.global_constants.dtu_consts import DtuConsts
from website.global_constants.file_name_consts import FileNameConsts
from website.requirement_graph import build_cache

CACHE_PATH = FileNameConsts.path_of_pkl + "requirement_graph.json"
COLUMNS = {
    "mandatory": DtuConsts.dtu_mandatory_prerequisites,
    "recommended": [DtuConsts.dtu_recommended_prerequisites, DtuConsts.dtu_old_recommended_prerequisites],
    "not_applicable": DtuConsts.dtu_not_applicable_together_with,
}


def _latest_info_csv():
    pattern = re.compile(r"scraped_info_(\d{4})_(\d{4})\.csv$")
    files = [f for f in glob.glob(os.path.join(FileNameConsts.scraped_data_folder_name, "scraped_info_*.csv"))
             if pattern.search(f)]
    if not files:
        raise FileNotFoundError("No scraped_info_<year>_<year>.csv found in scraped_data/")
    return max(files)


def _retired_names():
    names = {}
    pattern = os.path.join(FileNameConsts.scraped_data_folder_name, FileNameConsts.archived_courses_json + "_*.json")
    for path in sorted(glob.glob(pattern)):  # later years overwrite earlier ones
        with open(path, encoding="utf-8") as f:
            for courses in json.load(f).values():
                names.update(courses)
    return names


def build_requirement_graph(cache_path=CACHE_PATH):
    info = pd.read_csv(_latest_info_csv(), dtype=str)
    live = pd.read_csv(FileNameConsts.path_of_csv + FileNameConsts.name_of_csv + ".csv", dtype=str)
    live_names = dict(zip(live[FileNameConsts.df_index], live[FileNameConsts.df_name].fillna("")))
    institutes = dict(zip(live[FileNameConsts.df_index], live["INSTITUTE"]))
    live_set = set(live_names)
    retired = {c: n for c, n in _retired_names().items() if c not in live_set}

    rows = ((row[FileNameConsts.df_index], row) for _, row in info.iterrows())
    cache = build_cache(rows, live_names, retired, institutes, COLUMNS)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Requirement graph saved to {cache_path}: {len(cache['requirements'])} courses with requirements, "
          f"{len(cache['equivalents'])} with equivalents, "
          f"{len(cache['ambiguous_courses'])} with ambiguous requirement text.")
    return cache


if __name__ == "__main__":
    build_requirement_graph()
