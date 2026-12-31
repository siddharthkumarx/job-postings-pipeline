"""What the title rules (dbt/seeds) make of real job titles, read by the warehouse's own engine."""

import csv
import re
import sys
from pathlib import Path

import duckdb
import jinja2
import pytest

from jobpipe.site.build import LABELS

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import gen_marts_yml

SEEDS = Path("dbt/seeds")

FAMILY = {
    # An engineer is a software engineer only when the title says so. Until 29 December 2026
    # every other engineer was one too: 6,906 of 13,617.
    "Chemical Engineer": "other_engineer",
    "Senior Structural Engineer - Data Center": "other_engineer",
    "Project Engineer (New Graduates) - San Antonio": "other_engineer",
    "Lead Transportation Engineer - Traffic & ITS": "other_engineer",
    "GNC Engineer, Satellite Power Systems (Starlink)": "other_engineer",
    "Member of Technical Staff, DMPK Scientist": "other_engineer",
    "Field Application Engineer": "other_engineer",
    "Senior Software Engineer, Mapping Field Response": "software_engineer",
    "Software Engineer, Developer Experience": "software_engineer",
    "Software Engineer, CNC Tools": "software_engineer",
    "New Graduate Engineer, Software (Starship)": "software_engineer",
    "Staff Engineer - Backend/Java (REMOTE)": "software_engineer",
    "Senior Fullstack Engineer": "software_engineer",
    "Mobile Product Engineer, iOS": "software_engineer",
    "Compiler Engineer - New Grad": "software_engineer",
    "Rust Engineer": "software_engineer",
    "Senior C++ Engineer": "software_engineer",
    "Principal Distributed Systems Engineer": "software_engineer",
    "Founding Engineer, Verticals": "software_engineer",
    "Staff Engineer - Mobile/Kotlin (REMOTE)": "software_engineer",
    "Senior Engineer, Compiler": "software_engineer",
    "Principal UI Engineer": "software_engineer",
    "Sr .NET / Blazor Engineer": "software_engineer",
    "Mobile SDK Engineer": "software_engineer",
    "Splunk Developer": "software_engineer",
    "Senior Mainframe Systems Programmer - CICS/MQ": "software_engineer",
    # words of software in a title of another kind
    "CNC Programmer (Starship Components) - Level 4/5 (2nd Shift)": "other",
    "Product Developer - Haircare": "other",
    "Principal Product Manager, Software": "product_manager",
    "Sourcing Manager, Software & Services": "other",
    "Product Manager, Engineering Tools": "product_manager",
    # a systems, production or release engineer runs servers only when the title says so
    "Senior Systems Engineer, Payloads": "other_engineer",
    "Power Systems Engineer (Starship Avionics)": "hardware_engineer",
    "Mechanical Design Engineer, Production (Starlink)": "hardware_engineer",
    "Senior RF/EMC Engineer": "other_engineer",
    "Design Release Engineer - Chassis Suspension": "other_engineer",
    "Spacecraft Mechanical Production Engineer (II-III)": "hardware_engineer",
    "Build Engineer (Super Heavy Booster)": "other_engineer",
    "Linux Systems Engineer": "devops_sre",
    "Systems Engineer (Cloud)": "devops_sre",
    "Senior Systems Engineer, Virtualization": "devops_sre",
    "HPC Systems Engineer": "devops_sre",
    "Staff Production Engineer": "devops_sre",
    "Senior Platform Engineer (L5)": "devops_sre",
    "Cloud Infrastructure Engineer": "devops_sre",
    # D-030: 24 of 300 open roles drawn by lot had the wrong kind; these are of that draw
    "Security Officer - Full Time - Afternoon Shift": "other",
    "Physical Security Specialist": "other",
    "Security Engineer": "security",
    "Facility Security Officer (FSO)": "security",
    "Senior Security Counsel": "legal",
    "Data Center Manager": "other",
    "Venture Fund Manager": "other",
    "Manager, Software Engineering": "engineering_manager",
    "Senior Manager, Data Engineering": "engineering_manager",
    "Director of Engineering": "engineering_manager",
    "Manager, Sales Engineering": "solutions_engineer",
    "Senior Embedded Software Engineer": "software_engineer",
    "Embedded Firmware Engineer": "hardware_engineer",
    "Electronics Technician": "other",
    "RTL Design Engineer": "hardware_engineer",
    "Design Verification Engineer": "hardware_engineer",
    "Lab-on-a-Chip Research Associate": "other",
    "IT Applications Engineer": "it_support",
    "Systems Administrator": "it_support",
    "Infrastructure Engineer - Mechanical": "other_engineer",
    "Senior Datawarehouse Engineer": "data_engineer",
    "Software Engineer, Machine Learning": "ml_engineer",
    "Commercial Counsel": "legal",
    "Compliance Officer": "legal",
    "Payroll Compliance Specialist": "finance",
    "Accounts Payable Specialist": "finance",
    "Paid Social Manager": "marketing",
    "Partner Manager": "sales",
    "Partner Marketing Manager": "marketing",
    "Account Director": "sales",
    "HR Business Partner": "people_hr",
    "Implementation Lead": "customer_success",
    "Program Management Lead": "operations",
    # the work, not a word beside it: a guard, a technician or a therapist is not in Sales,
    # Marketing or Operations
    "Flex & Events Security Officer -Exhibition Space- Downtown Chicago": "other",
    "Part time Weekend Position- Commercial- Security Officer": "other",
    "Commercial HVAC Service Technician": "other",
    "Telecommunications Technician (Night Shift)": "other",
    "Materials R&D Technician, Silicon Crystal Growth": "other",
    "Board Certified Behavior Analyst (BCBA)": "other",
    "Registered Behavior Technician (RBT)": "other",
    "Account Executive (BCBA Preferred)": "sales",
    "Commercial Account Executive": "sales",
    "Communications Manager, Product & Tech": "marketing",
    "Data Center Operations Technician": "operations",
    "Security Engineer, GRC Sales": "security",
    "Security Engineer (PreSales)": "solutions_engineer",
    "Electrical Engineer, Substation Design R&D": "hardware_engineer",
    "Mechanical Engineer - Forward Deployed": "hardware_engineer",
    "Forward Deployed Engineer": "solutions_engineer",
    "Senior Embedded Software Integration Engineer": "software_engineer",
    "Senior Vehicle Integration Engineer": "other_engineer",
    "Integration Engineer, Professional Services": "solutions_engineer",
    # unchanged
    "Machine Learning Engineer, Monetization AI/ML": "ml_engineer",
    "Senior Data Engineer": "data_engineer",
    "Solutions Engineer": "solutions_engineer",
    "Director, Marketing": "marketing",
    "Nurse": "other",
}

LEVEL = {
    "Member of Technical Staff, Coding Agents": None,
    "Sr. Member of Technical Staff": "senior",
    "Principal Member of Technical Staff": "staff_principal",
    "Staff Software Engineer": "staff_principal",
    # an architect of solutions sells or advises: the title gives no level (D-030)
    "Solutions Architect": None,
    "Senior Solutions Architect": "senior",
    "Principal Solutions Architect": "staff_principal",
    "Data Architect": "staff_principal",
    # a plain architect is staff or principal, so a senior or lead one is not below that
    "Senior Data Architect": "staff_principal",
    "Lead Security Architect": "staff_principal",
    "Sr. Architect | Offensive Security": "staff_principal",
    "Associate Architect": "junior",
    "Junior Software Architect": "junior",
    "Architect II": "mid",
    "Director, Architect Relations": "director",
    "Senior Landscape Architect": "senior",
    "Lift Director": None,
    "Executive Assistant to the CEO": None,
    "Software Engineer, Ads Manager": None,
    "Mechanical Engineer VI": "staff_principal",
    "Software Engineer II": "mid",
    "Chief of Staff, IaaS and Compute Architecture": None,
    "Senior Director, Chief of Staff to the CEO": "director",
    "Vice President, Chief of Staff to the CEO": "vp_exec",
    "Chief Marketing Officer": "vp_exec",
    "Head of Data": "vp_exec",
}


def rules(name: str) -> list[dict[str, str]]:
    with (SEEDS / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read(title: str, name: str, column: str) -> str | None:
    """The first rule that fits, as int_title_labels.sql picks it."""
    con = duckdb.connect()
    con.execute(
        "create table r as select * from read_csv(?, header = true, all_varchar = true)",
        [str(SEEDS / name)],
    )
    row = con.execute(
        f"select {column} from r where regexp_matches(?, pattern) "
        "and (exclude_pattern is null or not regexp_matches(?, exclude_pattern)) "
        "order by cast(priority as integer) limit 1",
        [title, title],
    ).fetchone()
    return row[0] if row else None


@pytest.mark.parametrize(("title", "family"), FAMILY.items())
def test_the_kind_of_role_is_what_the_title_says(title: str, family: str) -> None:
    assert (read(title, "role_taxonomy.csv", "role_family") or "other") == family


@pytest.mark.parametrize(("title", "level"), LEVEL.items())
def test_the_level_is_what_the_title_says(title: str, level: str | None) -> None:
    assert read(title, "seniority_rules.csv", "seniority") == level


def macro(name: str, title: str) -> str | None:
    """What a macro of dbt/macros/normalise.sql makes of a title."""
    source = Path("dbt/macros/normalise.sql").read_text(encoding="utf-8")
    sql = jinja2.Environment().from_string(source + "{{ " + name + "('t') }}").render()
    row = duckdb.connect().execute(f"select {sql} from (select ?::varchar as t)", [title])
    return row.fetchall()[0][0]


def test_a_title_is_read_in_plain_spaces() -> None:
    """\\s of the warehouse knows only ASCII spaces: 63 titles held others."""
    for space in ("\u00a0", "\u2002", "\u2009", "\u202f", "\u3000", " \u00a0 "):
        title = f"{space}Senior{space}Data{space}Engineer{space}"
        assert macro("clean_title", title) == "Senior Data Engineer"
    assert macro("clean_title", "Data\u200b Engineer\ufeff") == "Data Engineer"
    assert macro("clean_title", "Growth  Lead – EU (m/f)") == "Growth Lead – EU (m/f)"


@pytest.mark.parametrize(
    ("title", "remote"),
    [
        ("Staff Engineer - Mobile/Kotlin (REMOTE)", True),
        ("Account Manager (Remote, USA)", True),
        ("Field Service Engineer - UK Remote", True),
        ("Senior Recruiting Contractor, Remote", True),
        ("Staff Engineer - Full Stack (Java/Kotlin) REMOTE", True),
        ("Serviceingenieur im Außendienst - Remote (m/w/d)", True),
        ("Remote Sensing Data Scientist", False),
        ("Product Manager - Imagery and Remote Sensing", False),
        ("Software Engineering Internship, Remote Vehicle Assistance (RVA)", False),
        ("Fleet Commander (Remote Pilot in Command)", False),
        ("Senior Electrical Engineer (Hybrid-Remote/Onsite)", False),
        ("Architect (Remote Eligible | Relocation Assistance Available)", False),
        ("Senior Network Engineer (NL, India Remote or Singapore Remote)", False),
        ("Staff Mechanical Engineer - Remote Maintenance", False),
        ("Software Engineer", False),
    ],
)
def test_a_title_says_remote_only_in_clear_words(title: str, remote: bool) -> None:
    assert (macro("title_remote", title) == "remote") is remote


def test_every_family_has_a_label_and_is_in_the_contract() -> None:
    families = {r["role_family"] for r in rules("role_taxonomy.csv")} | {"other"}
    assert families == set(gen_marts_yml.ROLE_FAMILIES)
    assert families <= set(LABELS)


def test_the_rules_carry_the_version_that_the_warehouse_reads() -> None:
    project = Path("dbt/dbt_project.yml").read_text(encoding="utf-8")
    wanted = re.search(r'taxonomy_version: "([^"]+)"', project)
    assert wanted is not None
    for name in ("role_taxonomy.csv", "seniority_rules.csv"):
        rows = rules(name)
        assert {r["taxonomy_version"] for r in rows} == {wanted[1]}
        assert len({r["priority"] for r in rows}) == len(rows)
