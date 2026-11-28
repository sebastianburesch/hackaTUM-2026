"""EX-02 acceptance: the fixture findings export as schema-valid SARIF 2.1.0 with stable fingerprints."""



from tests.support import BACKEND_DIR

SCHEMA = BACKEND_DIR / "tests" / "fixtures" / "sarif-2.1.0.schema.json"


