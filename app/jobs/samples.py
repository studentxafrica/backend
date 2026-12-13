"""
A sample of sources for development and staging, so collection has
something real to read before the reviewed employer list (STX-81) exists.

Not for production: these employers' terms haven't been checked for reuse.
`flask jobs add-sample-sources` refuses to run there.

Checked on 13 December 2026: each board answered, and each careers page was
allowed by its robots rules and could be read without a browser.
"""

SAMPLE_SOURCES = [
    # Job boards (Greenhouse, Lever and Workable) ---------------------------
    {"name": "One Acre Fund", "kind": "greenhouse", "address": "oneacrefund", "employer": "One Acre Fund"},
    {"name": "Moniepoint", "kind": "greenhouse", "address": "moniepoint", "employer": "Moniepoint"},
    {"name": "Jumia", "kind": "greenhouse", "address": "jumia", "employer": "Jumia"},
    {"name": "dLocal", "kind": "lever", "address": "dlocal", "employer": "dLocal"},
    {"name": "BURN Manufacturing", "kind": "workable", "address": "burn-manufacturing", "employer": "BURN Manufacturing"},
    {"name": "Apollo Agriculture", "kind": "workable", "address": "apollo-agriculture", "employer": "Apollo Agriculture"},

    # ReliefWeb: early-career jobs in Kenya. Starts paused, as it needs an
    # approved app name (RELIEFWEB_APPNAME) before it can be read.
    {"name": "ReliefWeb Kenya", "kind": "reliefweb", "address": "ken", "paused": True},

    # Careers pages ---------------------------------------------------------
    {"name": "Co-operative Bank", "kind": "careers_page", "address": "https://www.co-opbank.co.ke/careers/",
     "employer": "Co-operative Bank of Kenya"},
    {"name": "KRA", "kind": "careers_page", "address": "https://www.kra.go.ke/careers",
     "employer": "Kenya Revenue Authority"},
    {"name": "NCBA", "kind": "careers_page", "address": "https://ncbagroup.com/careers/", "employer": "NCBA Group"},
    {"name": "Diageo (EABL)", "kind": "careers_page", "address": "https://www.diageo.com/en/careers",
     "employer": "East African Breweries (Diageo)"},
]
