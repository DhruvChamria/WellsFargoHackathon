"""Value ranges and ratios copied from the research dump's read of the real archive.

Source: research/UC02_RESEARCH_MERGED.md section 2 and the codex/gemini dumps'
section 4 analyses of docs/Data and FAQs/data.zip (20 workloads, 19,900 GB total,
median 750 GB, range 150-3,000 GB; 3 policy cadences; job/integrity/scan ratios;
789/1499 isolated_copy; 1,151/1,499 expired at the incident instant; 12 dependency
edges with WL009 in-degree 6; 4 targets, 0 of them in Europe though 4 workloads are).
Nothing here is read by the engine; it only shapes what the generator produces.
"""

PLATFORMS = (
    "Linux", "Linux", "Linux", "Linux",
    "Oracle", "Oracle", "Oracle",
    "Windows", "Windows", "Windows",
    "Kubernetes", "Kubernetes",
    "SQL Server", "SAP HANA", "Hadoop", "PostgreSQL", "Exchange", "SAP", "VMware", "Elasticsearch",
)

REGIONS = ("India",) * 11 + ("US",) * 5 + ("Europe",) * 4  # 20 entries; 0 targets exist in Europe

TIERS = ("Tier-1",) * 8 + ("Tier-2",) * 9 + ("Tier-3",) * 3  # 20 entries

# (name, interval_hours, retention_days, workload_count_weight) - 3 cadences, cadence > every RPO
POLICY_TIERS = (
    ("Gold-Daily", 24, 30, 8),
    ("Silver-Weekly", 168, 90, 9),
    ("Bronze-Monthly", 720, 365, 3),
)

APPLICATIONS = (
    "Core Banking", "CRM", "Document Management", "API Platform", "Data Warehouse", "Payments",
    "Identity", "Monitoring", "File Services", "Mobile Banking", "Analytics", "Messaging",
    "Virtual Desktop", "Reporting", "HR Systems",
)

OWNERS = (
    "Banking Operations", "Customer Services", "Platform Engineering", "Risk & Compliance",
    "Infrastructure", "Digital Channels",
)

DEPENDENCY_TYPES = ("Identity", "Application", "API", "Database")

# target_id -> (name, type, region, capacity_tb, bandwidth_mbps, concurrent, isolated, immutable)
TARGETS = (
    ("TGT001", "Primary Backup Repository", "Disk", "India", 28, 1000, 5, False, False),
    ("TGT002", "Secondary Backup Repository", "Object Storage", "India", 60, 500, 3, False, False),
    ("TGT003", "Disaster Recovery Site", "DR Storage", "US", 100, 800, 4, False, False),
    ("TGT004", "Cyber Recovery Vault", "Isolated Vault", "India", 60, 300, 2, True, True),
)

# Job outcome ratios, from backup_history.csv: 1499 SUCCESS, 130 FAILED, 54 WARNING of 1683
JOB_STATUS_WEIGHTS = (("SUCCESS", 1499), ("FAILED", 130), ("WARNING", 54))
JOB_FAILURE_REASONS = (("NETWORK_ERROR", 48), ("TIMEOUT", 44), ("SOURCE_UNAVAILABLE", 38))

# recovery_points.csv ratios
INTEGRITY_WEIGHTS = (("VERIFIED", 1284), ("NOT_VERIFIED", 134), ("FAILED", 81))
SCAN_WEIGHTS = (("CLEAN", 1213), ("NOT_SCANNED", 217), ("SUSPICIOUS", 69))

SIZE_MIN_GB, SIZE_MODE_GB, SIZE_MAX_GB = 150, 750, 3000
POINTS_PER_WORKLOAD = 8  # kept small so "small"/"medium" profiles stay fast and byte-identical per seed

PROFILES = {
    "demo": 6,
    "small": 20,
    "medium": 50,
}


def weighted_choice(rng, weights):
    total = sum(weight for _, weight in weights)
    pick = rng.uniform(0, total)
    upto = 0
    for value, weight in weights:
        upto += weight
        if pick <= upto:
            return value
    return weights[-1][0]


def cycle(sequence, count, rng):
    """`count` items drawn from `sequence` in a shuffled, repeated order (deterministic)."""
    pool = list(sequence)
    rng.shuffle(pool)
    return [pool[i % len(pool)] for i in range(count)]
