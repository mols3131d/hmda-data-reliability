"""패키지 탐색으로 드러나는 도메인과 HMDA 데이터 패키지의 공개 범위."""

from pkgutil import iter_modules

import pytest

import hmda_reliability
from hmda_reliability import hmda_data

pytestmark = pytest.mark.component


def test_discoverable_packages_match_active_domains() -> None:
    domains = {m.name for m in iter_modules(hmda_reliability.__path__) if m.ispkg}
    assert domains == {
        "data_operations",
        "data_platform",
        "hmda_data",
        "incident_evaluation",
        "orchestration",
        "reliability",
        "reliability_ai",
        "runtime_ai",
    }


def test_hmda_data_does_not_advertise_an_empty_contracts_package() -> None:
    assert "contracts" not in {m.name for m in iter_modules(hmda_data.__path__)}
