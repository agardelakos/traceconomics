"""Made-up data for the website, written by the real export code.

The site's browser tests need a full `site/public/data` folder, but the real one is built from
the archive and the household survey microdata, which never leave the owner's machines. This
module makes up prices and survey baskets in the shape the pipeline uses, runs them through the
real series code (`index.build` via `combinations.iterate`), the real output writer and the real
site export, and so writes files in exactly the format the site reads. Only the loading of
prices and weights from the store is skipped; the store's own files and the archive are real,
holding made-up rows and label files.

The numbers mean nothing. They are fixed (no randomness), so two runs write the same files, except
the generation time in `metadata.json`, as with real builds.

    python tests/sitedata.py <out> [--state NAME] [--values a|b]   # e.g. site/public/data (its made-up inputs go in a temporary folder)

Real data pass through a few states every month and year (the HICP a month behind the CPI, then
caught up; a new year's January; a new survey year; Eurostat's income limits not yet out for our
newest survey's income year), and the site must work in each. `--state`
writes the data in one of them (`STATES`); the default is the HICP a month behind. The site's
browser tests run on every state in CI, so a test or a page that assumes one state fails there,
not on a release day.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import openpyxl

from traceconomics.archive.store import Archive
from traceconomics.export import site
from traceconomics.group_inflation import availability, combinations, output
from traceconomics.group_inflation.weights_used import CODED_2018_FROM, SUPPRESSED, Basket
from traceconomics.sources.elstat.parse import TOTAL

FIRST, LAST = 2008, 2026
LAST_MONTH = 9  # the made-up data end in September of the last year
# The HICP ends a month earlier, as the real data do for about a week every month: Eurostat
# publishes its item indices after ELSTAT's CPI. The site must say why those months are missing.
HICP_LAST = (LAST, LAST_MONTH - 1)  # (year, month)
HICP_LAST_MONTH = HICP_LAST[1]
SURVEYS = range(2008, 2025)
# The last EU-SILC survey year with Eurostat's income limits. Survey y describes incomes of y - 1,
# so the year after our newest household survey gives our limits a PPS version and a comparison
# with Eurostat's (the Groups page's income panel); without it, neither.
SILC_LAST = 2025
PUBLISHED = datetime(2026, 10, 1)  # noqa: DTZ001  naive UTC, as the store's TIMESTAMP columns hold it

# The states real data pass through, each a full data set. The values above are the default's.
STATES = {
    # ELSTAT's CPI is out, Eurostat's HICP for the same month not yet: about a week every month.
    "hicp-behind": {
        "last": (2026, 9),
        "hicp_last": (2026, 8),
        "surveys": range(2008, 2025),
        "silc_last": 2025,
        "published": (2026, 10, 1),
    },
    # Eurostat's HICP has caught up: the rest of every month.
    "hicp-caught-up": {
        "last": (2026, 9),
        "hicp_last": (2026, 9),
        "surveys": range(2008, 2025),
        "silc_last": 2025,
        "published": (2026, 10, 20),
    },
    # A new year's first month (January's CPI, out in February): a new chain link at December and,
    # for the new year, weights from a first estimate; the HICP still ends in December.
    "january": {
        "last": (2027, 1),
        "hicp_last": (2026, 12),
        "surveys": range(2008, 2025),
        "silc_last": 2025,
        "published": (2027, 2, 13),
    },
    # A new survey year has come in: the last year's weights go from a first estimate to final.
    "new-survey": {
        "last": (2026, 9),
        "hicp_last": (2026, 8),
        "surveys": range(2008, 2026),
        "silc_last": 2026,
        "published": (2026, 10, 1),
    },
    # Eurostat's income limits for our newest survey's income year aren't out yet: our limits have
    # no PPS version, and Eurostat's are for an earlier income year, so the two aren't compared.
    "silc-behind": {
        "last": (2026, 9),
        "hicp_last": (2026, 8),
        "surveys": range(2008, 2025),
        "silc_last": 2024,
        "published": (2026, 10, 1),
    },
}
DEFAULT_STATE = "hicp-behind"

# A second set of values for the same state (`--values b`): every price trend, basket share,
# income limit, count and consistency figure differs from the first. The site built on each set
# shows the same pages with other numbers, so a figure that reads the same in both builds was
# typed into a page or component, not taken from the data (`site/scripts/same-in-both.mjs`).
# Each set: (a salt for the per-code numbers, a factor for the rest). "a" is the usual data.
VALUE_SETS = {"a": ("", 1.0), "b": ("b", 1.0731)}
DEFAULT_VALUES = "a"
SALT, SCALE = VALUE_SETS[DEFAULT_VALUES]


def use_values(name: str) -> None:
    """Make the module's numbers one of `VALUE_SETS` (module-wide, like `use_state`)."""
    global SALT, SCALE
    SALT, SCALE = VALUE_SETS[name]


def use_state(name: str) -> None:
    """Make the module's data describe one of `STATES` (module-wide, as the generator reads these names)."""
    global LAST, LAST_MONTH, HICP_LAST, HICP_LAST_MONTH, SURVEYS, SILC_LAST, PUBLISHED
    state = STATES[name]
    LAST, LAST_MONTH = state["last"]
    HICP_LAST = state["hicp_last"]
    HICP_LAST_MONTH = HICP_LAST[1]
    SURVEYS = state["surveys"]
    SILC_LAST = state["silc_last"]
    PUBLISHED = datetime(*state["published"])  # noqa: DTZ001  naive UTC, as the store's TIMESTAMP columns hold it


# A small COICOP 2018 tree (compact codes, as the store holds them): division -> group -> leaves.
TREE = {
    "01": {"011": ["0111", "0114"], "012": ["0122"]},
    "02": {"021": ["0212"]},
    "03": {"031": ["0312"]},
    "04": {"041": ["0411"], "042": ["0421"], "045": ["0451"]},
    "05": {"051": ["0511"]},
    "06": {"061": ["0611"]},
    "07": {"072": ["0722"], "073": ["0732"]},
    "08": {"083": ["0830"]},
    "09": {"094": ["0941"]},
    "10": {"101": ["1010"], "102": ["1020"], "105": ["1050"]},
    "11": {"111": ["1111"]},
    "12": {"121": ["1211"]},
    "13": {"131": ["1311"]},
}
IMPUTED_RENT, TUTORING = "0421", "1050"  # no price index of their own: priced with 04.1.1 and 10.2.0
UNPRICED = {IMPUTED_RENT, TUTORING}
SMALL = "0114"  # reported by too few households in the poorest groups
NAMES = {
    "01": ("Food and drinks", "Τρόφιμα και ποτά"),
    "02": ("Tobacco", "Καπνός"),
    "03": ("Clothing", "Ένδυση"),
    "04": ("Housing and energy", "Στέγαση και ενέργεια"),
    "05": ("Furnishings", "Επίπλωση"),
    "06": ("Health", "Υγεία"),
    "07": ("Transport", "Μεταφορές"),
    "08": ("Communication", "Επικοινωνία"),
    "09": ("Recreation", "Αναψυχή"),
    "10": ("Education", "Εκπαίδευση"),
    "11": ("Restaurants", "Εστιατόρια"),
    "12": ("Insurance and finance", "Ασφάλιση και χρηματοοικονομικά"),
    "13": ("Personal care", "Προσωπική φροντίδα"),
}


def codes() -> list[str]:
    out = []
    for div, groups in TREE.items():
        out.append(div)
        for grp, leaves in groups.items():
            out += [grp, *leaves]
    return out


def _seed(code: str) -> int:
    return int(hashlib.sha256((SALT + code).encode()).hexdigest()[:8], 16)


def level(code: str, year: int, month: int, *, hicp: bool = False) -> float:
    """A made-up price index: a steady trend per code, a seasonal wave, and a 2022 jump for energy."""
    t = (year - FIRST) * 12 + month
    trend = 0.004 + (_seed(code) % 9) * 0.0035 + (0.002 if hicp else 0.0)
    wave = 0.012 * math.sin(2 * math.pi * month / 12 + _seed(code) % 6)
    jump = 0.25 if code.startswith("045") and t >= (2022 - FIRST) * 12 else 0.0
    return round(100 * math.exp(trend * t / 12 + wave + jump), 3)


def blocks(*, hicp: bool = False) -> dict[int, dict]:
    """{year: {code: {"YYYY-MM": index}}}: each year's months and the December before it."""
    priced = [c for c in codes() if not c.startswith(tuple(u[:3] for u in UNPRICED))] + ([] if hicp else [TOTAL])
    end = HICP_LAST if hicp else (LAST, LAST_MONTH)
    out = {}
    for y in range(FIRST, end[0] + 1):
        months = [(y - 1, 12)] + [(y, m) for m in range(1, (end[1] if y == end[0] else 12) + 1)]
        out[y] = {c: {f"{yy}-{mm:02d}": level(c, yy, mm, hicp=hicp) for yy, mm in months} for c in priced}
    return out


def basket(survey: int, grouping: str, group: str, *, spending: str, imputed_rent: str) -> Basket:
    """Shares at every level; poorer groups spend more on food and housing, richer on transport."""
    rank = int(group[1]) - 1 if group[:1] == "Q" else {"renter": 1, "owner": 3, "pensioners": 1}.get(group, 2)
    tilt = (rank - 2) * 0.01 + {"A": 0.0, "B": 0.002, "C": -0.002}.get(grouping, 0.0) + (survey - 2016) * 0.0005
    leaf = {}
    for code in (c for c in codes() if len(c) == 4 and c not in UNPRICED):
        base = 0.05 + (_seed(code) % 5) * 0.012
        if code[:2] in ("01", "04"):
            base -= tilt
        elif code[:2] in ("07", "09", "11"):
            base += tilt
        leaf[code] = max(base + (0.004 if spending == "all" and code[:2] == "01" else 0.0), 0.01)
    if imputed_rent == "included" and group != "renter":
        leaf[IMPUTED_RENT] = 0.12
    if survey >= CODED_2018_FROM:
        # Coded in COICOP 2018: tutoring in 10.5, apart from the school levels.
        leaf[TUTORING] = 0.3 * (leaf["1010"] + leaf["1020"])
        leaf["1010"] *= 0.7
        leaf["1020"] *= 0.7
    total = sum(leaf.values())
    shares = {c: v / total for c, v in leaf.items()}
    for code in list(shares):
        for parent in (code[:3], code[:2]):
            shares[parent] = shares.get(parent, 0.0) + shares[code]
    tiers = dict.fromkeys(shares, "normal")
    if group == "Q1":
        tiers[SMALL] = SUPPRESSED
    return Basket(shares, tiers)


def baskets() -> dict[tuple[str, str], dict]:
    """{(spending, imputed rent): {(survey, grouping, group): Basket}}, as `combinations.iterate` takes them."""
    out = {}
    for spending in combinations.OPTIONS["spending"]:
        for imputed in combinations.OPTIONS["imputed_rent"]:
            out[(spending, imputed)] = {
                (h, g, q): basket(h, g, q, spending=spending, imputed_rent=imputed)
                for h in SURVEYS
                for g, q in combinations.GROUPS
            }
    return out


# The store: Parquet files in the store's layout, read through the real `open_views`.

COLUMNS = [
    "dataset",
    "archive_dataset",
    "key",
    "ref_period",
    "published_at",
    "published_at_quality",
    "retrieved_at",
    "value",
    "value_text",
    "status",
    "flags",
    "raw_sha256",
    "parser_version",
]


def _write_dataset(store: Path, dataset: str, dims: list[str], rows) -> None:
    """rows: (archive_dataset, {dim: value}, ref_period, value)."""
    folder = store / "observations" / dataset.replace(":", ".")
    folder.mkdir(parents=True, exist_ok=True)
    text = io.StringIO()
    w = csv.writer(text, lineterminator="\n")
    w.writerow(COLUMNS[:3] + dims + COLUMNS[3:])
    sha = hashlib.sha256(dataset.encode()).hexdigest()
    for archive_dataset, d, period, value in rows:
        key = ",".join(f"{k}={d[k]}" for k in dims)
        w.writerow(
            [
                dataset,
                archive_dataset,
                key,
                *(d[k] for k in dims),
                period,
                PUBLISHED.isoformat(sep=" "),
                "first_seen",
                PUBLISHED.isoformat(sep=" "),
                value,
                repr(value),
                "final",
                None,
                sha,
                "1",
            ]
        )
    part = folder / "rows.csv"
    part.write_text(text.getvalue(), encoding="utf-8", newline="\n")
    types = dict.fromkeys(COLUMNS[:3] + dims + COLUMNS[3:], "VARCHAR")
    types.update(published_at="TIMESTAMP", retrieved_at="TIMESTAMP", value="DOUBLE")
    con = duckdb.connect()
    con.execute(
        f"COPY (SELECT * FROM read_csv('{part.as_posix()}', header = true, columns = {types!r})) "
        f"TO '{(folder / '00001-made-up.parquet').as_posix()}' (FORMAT parquet)"
    )
    part.unlink()


def _cpi_rows(cpi):
    for y, block in cpi.items():
        for code, series in block.items():
            for period, v in series.items():
                yield f"elstat/doc-cpi07-{y}", {"freq": "M", "unit": "I20", "coicop18": code, "geo": "GR"}, period, v


def _published_rates(cpi):
    """ELSTAT's twelve-month rates as table 05 holds them (fractions), from the same made-up index."""
    total = {p: v for block in cpi.values() for p, v in block[TOTAL].items()}
    for period in sorted(total):
        y, m = period.split("-")
        before = total.get(f"{int(y) - 1}-{m}")
        if before:
            yield "elstat/doc-cpi05", {"freq": "M", "unit": "RCH_A_FR", "geo": "GR"}, period, total[period] / before - 1


BAND_DIMS = [
    "geo",
    "grouping",
    "group",
    "spending",
    "imputed_rent",
    "price_source",
    "weights_timing",
    "tutoring",
    "unit",
    "measure",
]


def _band_rows():
    gaps = [(g, site.GAP) for g in combinations.GROUPINGS]
    for s in combinations.settings():
        end = HICP_LAST if s["price_source"] == "hicp" else (LAST, LAST_MONTH)
        months = [f"{y}-{m:02d}" for y in range(2010, LAST + 1) for m in range(1, 13) if (y, m) <= end]
        for g, q in combinations.GROUPS + gaps:
            gap = q == site.GAP
            for unit, periods in (
                (("RCH_A_GAP", months), ("RCH_A_AVG_GAP", [str(y) for y in range(2010, LAST)]))
                if gap
                else (("RCH_A", months), ("RCH_A_AVG", [str(y) for y in range(2010, LAST)]))
            ):
                d = {"geo": "GR", "grouping": g, "group": q, **s, "unit": unit, "measure": "se"}
                for n, p in enumerate(periods):
                    yield (
                        "oet-local/hbs-bands-gr",
                        d,
                        p,
                        round((0.08 + 0.04 * math.sin(n / 9) ** 2 + (0.05 if gap else 0)) * SCALE, 4),
                    )


LIMIT_DIMS = ["geo", "grouping", "group", "unit", "measure"]
SILC_DIMS = ["freq", "quant_inc", "statinfo", "unit", "geo"]
PPS_PER_EUR = 1 / 0.86  # a made-up purchasing power factor, the same every year


def _limit(year: int, k: int) -> float:
    """A made-up upper limit of fifth k (1-4) in euros a year, rising by about 2% a year."""
    return (4000 + 3200 * k + 60 * k * k) * 1.02 ** (year - 2008) * SCALE


def _limit_rows():
    for year in SURVEYS:
        for k in range(1, 5):
            d = {"geo": "GR", "grouping": "B", "group": f"Q{k}", "unit": "EUR_PER_ADULT_EQ_Y"}
            yield "oet-local/hbs-limits-gr", {**d, "measure": "limit"}, str(year), round(_limit(year, k))
            yield (
                "oet-local/hbs-limits-gr",
                {**d, "measure": "se"},
                str(year),
                round((40 + 9 * k + (year % 5)) * SCALE, 1),
            )


def _group_count_rows():
    types = ["A1", "A1_DCH", "A2", "A2_DCH", "A_GE3", "A_GE3_DCH"]
    for year in SURVEYS:
        for k in range(1, 6):
            d = {"geo": "GR", "grouping": "B", "group": f"Q{k}", "measure": "n_households"}
            yield "oet-local/hbs-groups-gr", d, str(year), round((900 + 37 * k + (year % 7)) * SCALE)
        weights = [26, 2, 28, 24, 14, 6] if not SALT else [23, 3, 30, 22, 15, 7]  # made-up shares of households, in %
        for t, w in zip(types, weights, strict=True):
            for measure, v in (("n_households", round(60 * w * SCALE)), ("households_weighted", 41000 * w)):
                yield (
                    "oet-local/hbs-groups-gr",
                    {"geo": "GR", "grouping": "hhtype", "group": t, "measure": measure},
                    str(year),
                    v,
                )
        for measure, v in (("n_households", round(6000 * SCALE)), ("households_weighted", 4100000)):
            yield (
                "oet-local/hbs-groups-gr",
                {"geo": "GR", "grouping": "all", "group": "all", "measure": measure},
                str(year),
                v,
            )


def _silc_rows():
    """Eurostat's limits (EU-SILC survey y describes incomes of y - 1): about 4% under ours, as in
    the real data (a little more in the second value set), from the survey year after the first
    made-up household survey to `SILC_LAST`."""
    for survey in range(SURVEYS[0] + 1, SILC_LAST + 1):
        for k in range(1, 5):
            eur = round(_limit(survey - 1, k) * (0.96 if not SALT else 0.947))
            for unit, v in (("EUR", eur), ("PPS", round(eur * PPS_PER_EUR))):
                yield (
                    "eurostat/ilc_di01",
                    {"freq": "A", "quant_inc": f"QU{k}", "statinfo": "TC", "unit": unit, "geo": "GR"},
                    str(survey),
                    v,
                )


def write_store(store: Path, cpi, hicp) -> None:
    _write_dataset(
        store,
        "elstat:cpi07",
        ["freq", "unit", "coicop18", "geo"],
        (r for r in _cpi_rows(cpi) if int(r[0][-4:]) >= 2011),
    )  # table 07 from 2011, as ELSTAT re-issued it
    _write_dataset(store, "elstat:cpi05", ["freq", "unit", "geo"], _published_rates(cpi))
    _write_dataset(
        store,
        "eurostat:prc_hicp_minr",
        ["freq", "unit", "coicop18", "geo"],
        (
            ("eurostat/prc_hicp_minr", {"freq": "M", "unit": "I25", "coicop18": c, "geo": "GR"}, p, v)
            for block in hicp.values()
            for c, series in block.items()
            for p, v in series.items()
        ),
    )
    _write_dataset(
        store,
        "oet-local:hbs_weights",
        ["geo", "grouping", "group", "coicop18", "measure"],
        (
            (
                "oet-local/hbs-weights-gr",
                {"geo": "GR", "grouping": "all", "group": "all", "coicop18": c, "measure": "share"},
                str(h),
                v,
            )
            for h in SURVEYS
            for c, v in basket(h, "all", "all", spending="purchases", imputed_rent="excluded").shares.items()
        ),
    )
    _write_dataset(store, "oet-local:hbs_bands", BAND_DIMS, _band_rows())
    _write_dataset(store, "oet-local:hbs_limits", LIMIT_DIMS, _limit_rows())
    _write_dataset(store, "oet-local:hbs_groups", ["geo", "grouping", "group", "measure"], _group_count_rows())
    _write_dataset(store, "eurostat:ilc_di01", SILC_DIMS, _silc_rows())


# The archive: the label files the export reads, made up in their publishers' formats.


def _labels_csv() -> bytes:
    text = io.StringIO()
    w = csv.writer(text, quoting=csv.QUOTE_ALL, lineterminator="\n")
    w.writerow(["c", "notation", "label_en", "label_el"])
    for code in codes():
        en, el = NAMES[code[:2]]
        if len(code) > 2:
            en, el = f"{en}, item {code}", f"{el}, είδος {code}"
        notation = code[:2] + "".join(f".{d}" for d in code[2:])
        # Only items carry a marker of the kind of product, as in the real file.
        kind = (" (S)", " (Υ)") if len(code) == 4 else ("", "")
        w.writerow(
            [
                f"http://data.europa.eu/ed1/ecoicop2/{code}",
                notation,
                f"{notation} {en}{kind[0]}",
                f"{notation} {el}{kind[1]}",
            ]
        )
    return text.getvalue().encode("utf-8")


def _table_103(lang: str) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    for _ in range(4):
        sheet.append(["Made-up table 1.03"])
    sheet.append([None, None, "01", NAMES["01"][0 if lang == "EN" else 1].upper()])
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def write_archive(root: Path) -> Archive:
    archive = Archive(root)
    when = PUBLISHED.replace(tzinfo=UTC)
    archive.store_bytes("eu-vocabularies", "ecoicop2-labels", _labels_csv(), url=None, retrieved_at=when, ext=".csv")
    for n, lang in enumerate(("EN", "GR")):
        archive.store_bytes(
            "elstat",
            f"doc-10{n}",
            _table_103(lang),
            url=None,
            retrieved_at=when,
            ext=".xlsx",
            extra={"original_name": f"SFA05_TB_AN_00_2024_103_F_{lang}.xlsx"},
        )
    return archive


def group_inflation_outputs(outputs: Path, store_con, cpi, hicp, kept) -> None:
    """What `traceconomics group-inflation run --combinations all` writes, from the made-up inputs."""
    folder = outputs / "gr" / "m1"
    writer, summaries = output.Writer(folder), []
    for _, series, used in combinations.iterate(None, None, blocks={"cpi": cpi, "hicp": hicp}, baskets=kept):
        writer.add(series, used)
        summaries += [availability.Summary.of(s) for s in series]
    writer.close()
    availability.write(folder, availability.build(summaries))
    output.write_metadata(
        folder, first_period=writer.first_period, last_period=writer.last_period, manifest=output.manifest(store_con)
    )


def consistency_outputs(outputs: Path, store_con) -> None:
    """What `traceconomics consistency run` writes, made up so each way a check can stand appears once:
    one explained by rounding and a written finding (June 2001, whose page is in the site's
    content), one whose differences have no known cause, one where every period agrees, the
    household types with a year whose official variable can't be compared, and the income limits
    question, built by the real code from the made-up store."""
    from traceconomics.consistency import hbs, run
    from traceconomics.consistency.record import Check, Comparison

    def check(cid, unit, rows):
        c = Check(
            cid,
            "gr",
            unit,
            1e-9,
            {"source": "elstat:cpi05", "reference": "elstat-cpi-rates", "label": "published"},
            {"source": "elstat:cpi05", "reference": "elstat-cpi-rates", "label": "rebuilt"},
        )
        c.comparisons = rows
        return c

    # 2000-07 to 2002-06; the second value set runs on to 2002-12, so the share that agrees differs.
    months = [f"{2000 + (6 + i) // 12}-{(6 + i) % 12 + 1:02d}" for i in range(24 if not SALT else 30)]
    own = [Comparison(p, 3.0 + i / 100, 3.0 + i / 100, True) for i, p in enumerate(months)]
    own[7] = Comparison(months[7], 3.1, 3.07, False, "rounding")  # 2001-02
    own[11] = Comparison(months[11], 3.9332, 3.9239, False, "revision", "june-2001")  # 2001-06
    rebuilt = [
        Comparison(p, 2.0, 2.0 + (0.13 if i % 4 == 3 else 0.0), i % 4 != 3, "" if i % 4 != 3 else "not-known")
        for i, p in enumerate(months[:12])
    ]
    items = [Comparison(p, 1.5, 1.5, True) for p in months[:12]]
    items[5] = Comparison(months[5], 1.5, 1.6, False, "rounding")  # consistent, with one difference to rounding
    types = {
        year: {
            g: {
                "share_households": (None, s),
                "elstat_share_households": (None, s + (0.02 if year == 2023 else 0.003)),
                "agreement": (None, 0.27 if year == 2023 else 0.98),
                "elstat_status": ("unusable: made up" if year == 2023 else "compared", None),
            }
            for g, s in (("A1", 0.26), ("A2", 0.28))
        }
        for year in (2022, 2023)
    }

    # The spending table: 2013 matches to the cent (with one band and one excused item), 2014's
    # household totals differ, so its differing item links to the survey-weights finding.
    def column(households, items):
        return {
            "households": {
                "published": (None, households[0]),
                "ours": (None, households[1]),
                "result": ("matched" if households[0] == households[1] else "differs", None),
            },
            **{
                code: {
                    "item": (f"Item {code}", None),
                    "published": (None, pub),
                    "ours": (None, ours),
                    "result": (res, None),
                }
                for code, pub, ours, res in items
            },
        }

    spending = {
        2013: {
            "All households": column(
                (4178116, 4178116), [("01111", 12.34, 12.3412, "matched"), ("07242", 17.5, 1.02, "excused")]
            ),
            "1 member": column((1072760, 1072760), [("01111", 7.1, 7.1, "matched")]),
        },
        2014: {
            "All households": column(
                (4152372, 4136073), [("01111", 12.0, 12.0, "matched"), ("01112", 3.2, 3.25, "differs")]
            )
        },
    }
    checks = [
        check("gr-cpi-rates-own-index", "percent", own),
        check("gr-cpi-rates-rebuilt", "percent", rebuilt),
        check("gr-cpi-rebuilt-items", "percent, one decimal", items),
        hbs.household_types(types, []),
        hbs.spending(spending),
    ]
    made_up = [
        (
            "gr-renters",
            "percent",
            {
                "census": {"2011": 21.7, "2021": 24.5},
                "hbs": {"2011": 20.8, "2021": 16.8, "2022": 17.2, "2023": 18.3, "2024": 18.9},
                "silc": {"2024": 24.5},
            },
        ),
        (
            "gr-rent-paid",
            "EUR",
            {
                "national_accounts": {"2021": 7.233e9, "2022": 7.775e9},
                "hbs": {"2021": 2.77e9},
                "aade": {"2022": 7857453360.18},
            },
        ),
        ("gr-household-income", "EUR", {"national_accounts": {"2022": 140.001e9}, "aade": {"2022": 91674362821.89}}),
        (
            "gr-rent-weight",
            "percent",
            {
                "cpi": {"2023": 3.53, "2024": 3.63},
                "hicp": {"2023": 3.15, "2024": 3.11},
                "hbs": {"2023": 4.0, "2024": 4.23},
            },
        ),
        (
            "gr-rent-change",
            "index",
            {
                "cpi": {"2015": 100.0, "2020": 92.2, "2021": 92.3, "2022": 93.5},
                "hbs": {"2015": 100.0, "2020": 115.1, "2021": 119.4, "2022": 120.1},
                "silc": {"2015": 100.0, "2020": 103.2, "2021": 110.8, "2022": 117.1},
            },
        ),
        (
            "gr-unemployment",
            "persons",
            {"lfs": {"2023": 470000.0, "2024": 400000.0}, "register": {"2023": 954795.0, "2024": 896099.0}},
        ),
    ]
    # Each source as the real question describes it (dataset, reference, definition): only the values are made up.
    from traceconomics.consistency.questions import SOURCES

    extra = []
    for qid, unit, values in made_up:
        # The other value set scales every figure, but not an index's base year (100).
        values = {k: {p: v if v == 100.0 else v * SCALE for p, v in by.items()} for k, by in values.items()}
        q = hbs.Question(qid, "gr", unit, [{"label": k, **SOURCES[qid][k]} for k in values])
        q.values = values
        extra.append(q)
    run.write(checks, outputs, run.all_questions(store_con) + extra)


def generate(
    out: Path, work: Path, *, log=print, state: str = DEFAULT_STATE, values: str = DEFAULT_VALUES
) -> list[Path]:
    """Write the made-up site data into `out` (e.g. site/public/data); `work` holds the store,
    the archive and the group-inflation outputs."""
    from traceconomics.store.query import open_views

    use_state(state)
    use_values(values)
    try:
        cpi, hicp, kept = blocks(), blocks(hicp=True), baskets()
        write_store(work / "store", cpi, hicp)
        archive = write_archive(work / "archive")
        con = duckdb.connect()
        open_views(con, work / "store")
        group_inflation_outputs(work / "outputs", con, cpi, hicp, kept)
        consistency_outputs(work / "outputs", con)
        return site.export(
            con, archive, work / "outputs", out, log=log, blocks={"cpi": cpi, "hicp": hicp}, baskets=kept
        )
    finally:
        # Back to the default, so later callers in the same process (tests) see the usual data.
        use_state(DEFAULT_STATE)
        use_values(DEFAULT_VALUES)


if __name__ == "__main__":
    args = sys.argv[1:]
    chosen, numbers = DEFAULT_STATE, DEFAULT_VALUES
    for flag, allowed in (("--state", STATES), ("--values", VALUE_SETS)):
        if flag in args[1:]:
            i = args.index(flag)
            if i + 1 >= len(args) or args[i + 1] not in allowed:
                sys.exit(f"{__doc__}\nStates: {', '.join(STATES)}; value sets: {', '.join(VALUE_SETS)}")
            chosen, numbers = (args[i + 1], numbers) if flag == "--state" else (chosen, args[i + 1])
            del args[i : i + 2]
    if len(args) != 1:
        sys.exit(f"{__doc__}\nStates: {', '.join(STATES)}; value sets: {', '.join(VALUE_SETS)}")
    target = Path(args[0])
    # Not next to the target: everything under site/public is published with the site.
    with tempfile.TemporaryDirectory() as scratch:
        files = generate(target, Path(scratch), state=chosen, values=numbers)
    print(f"Wrote {len(files)} files to {target} (state {chosen}, values {numbers})")
