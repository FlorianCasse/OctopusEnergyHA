"""Tests pour les capteurs Facture électricité / gaz (demandes de paiement)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.octopus_french.sensors.descriptions import LEDGER_SENSORS
from custom_components.octopus_french.sensors.ledger import OctopusLedgerSensor

ELECTRICITY_BILL = next(d for d in LEDGER_SENSORS if d.key == "electricity_bill")
GAS_BILL = next(d for d in LEDGER_SENSORS if d.key == "gas_bill")


def _make_sensor(payment_requests: dict, description=ELECTRICITY_BILL):
    coordinator = MagicMock()
    coordinator.data = {"payment_requests": payment_requests, "ledgers": {}}
    return OctopusLedgerSensor(coordinator, "A-12345678", description)


def test_cleared_bill_shows_total_amount():
    """Une facture prélevée (customerAmount=0) affiche son montant total."""
    sensor = _make_sensor(
        {
            "FRA_ELECTRICITY_LEDGER": {
                "paymentStatus": "CLEARED",
                "totalAmount": 7210,
                "customerAmount": 0,
                "expectedPaymentDate": "2026-10-13",
            }
        }
    )
    assert sensor.native_value == pytest.approx(72.10)
    attrs = sensor.extra_state_attributes
    assert attrs["payment_status"] == "cleared"
    assert attrs["total_amount"] == pytest.approx(72.10)
    assert attrs["customer_amount"] == 0


def test_gas_bill_uses_gas_ledger():
    """Le capteur gaz lit la demande de paiement du ledger gaz."""
    sensor = _make_sensor(
        {
            "FRA_ELECTRICITY_LEDGER": {"totalAmount": 7210, "customerAmount": 0},
            "FRA_GAS_LEDGER": {"totalAmount": 11916, "customerAmount": 0},
        },
        GAS_BILL,
    )
    assert sensor.native_value == pytest.approx(119.16)


def test_falls_back_to_customer_amount_without_total():
    """Sans totalAmount, on retombe sur customerAmount."""
    sensor = _make_sensor({"FRA_ELECTRICITY_LEDGER": {"customerAmount": 5000}})
    assert sensor.native_value == pytest.approx(50.0)


def test_no_payment_request():
    """Aucune demande de paiement : pas de valeur, statut no_data."""
    sensor = _make_sensor({})
    assert sensor.native_value is None
    assert sensor.extra_state_attributes == {
        "ledger_type": "FRA_ELECTRICITY_LEDGER",
        "status": "no_data",
    }


def test_attributes_tolerate_null_amounts():
    """Des montants à null ne font pas planter le calcul des attributs."""
    sensor = _make_sensor(
        {
            "FRA_ELECTRICITY_LEDGER": {
                "paymentStatus": None,
                "totalAmount": None,
                "customerAmount": None,
            }
        }
    )
    assert sensor.native_value is None
    attrs = sensor.extra_state_attributes
    assert attrs["payment_status"] == ""
    assert attrs["total_amount"] is None
    assert attrs["customer_amount"] is None


def _client_with(edges, total, has_next=False):
    from custom_components.octopus_french.octopus_french import OctopusFrenchApiClient

    client = OctopusFrenchApiClient.__new__(OctopusFrenchApiClient)

    async def fake(query, variables):
        return {
            "data": {
                "paymentRequests": {
                    "paymentRequest": {
                        "totalCount": total,
                        "pageInfo": {"hasNextPage": has_next},
                        "edges": edges,
                    }
                }
            }
        }

    client.execute_with_auth = fake
    return client


def _edge(status, date, total):
    return {
        "node": {
            "paymentStatus": status,
            "totalAmount": total,
            "customerAmount": total,
            "expectedPaymentDate": date,
        }
    }


def test_native_value_unchanged_and_diagnostics_sorted():
    """Valeur native = 1re demande ; tri par date réservé au diagnostic."""
    import asyncio

    client = _client_with(
        [
            _edge("FAILED", "2026-12-01", 1000),
            _edge("CLEARED", "2026-12-10", 2000),
            _edge("CLEARED", "2026-11-10", 3000),
        ],
        3,
    )
    node = asyncio.run(client.get_payment_requests("L"))
    sensor = _make_sensor({"FRA_ELECTRICITY_LEDGER": node})
    assert sensor.native_value == pytest.approx(10.0)
    attrs = sensor.extra_state_attributes
    assert attrs["payment_status"] == "failed"
    assert attrs["expected_payment_date"] == "2026-12-01"
    assert attrs["payment_requests_seen"] == 3
    assert attrs["payment_requests_sample_incomplete"] is False
    assert [r["expected_payment_date"] for r in attrs["recent_payment_requests"]] == [
        "2026-12-10",
        "2026-12-01",
        "2026-11-10",
    ]


def test_more_than_page_flags_incomplete_sample():
    """13 demandes : seules 10 lues, l'échantillon est signalé incomplet."""
    import asyncio

    edges = [_edge("CLEARED", f"2026-{m:02d}-10", 100) for m in range(1, 11)]
    client = _client_with(edges, 13, has_next=True)
    node = asyncio.run(client.get_payment_requests("L"))
    attrs = _make_sensor({"FRA_ELECTRICITY_LEDGER": node}).extra_state_attributes
    assert attrs["payment_requests_seen"] == 10
    assert attrs["payment_requests_total"] == 13
    assert attrs["payment_requests_sample_incomplete"] is True
    assert len(attrs["recent_payment_requests"]) == 3


def test_null_first_node_keeps_historic_behaviour():
    """1er noeud nul suivi d'une demande valide : pas de donnees (v4.6.1)."""
    import asyncio

    client = _client_with([{"node": None}, _edge("CLEARED", "2026-12-10", 2000)], 2)
    assert asyncio.run(client.get_payment_requests("L")) is None


def test_position_distinguishes_orders():
    """A-B-C et A-C-B donnent des positions d'origine distinctes."""
    import asyncio

    a, b, c = (
        _edge("FAILED", "2026-12-01", 100),
        _edge("CLEARED", "2026-12-10", 200),
        _edge("CLEARED", "2026-11-10", 300),
    )

    def positions(edges):
        node = asyncio.run(_client_with(edges, 3).get_payment_requests("L"))
        attrs = _make_sensor({"FRA_ELECTRICITY_LEDGER": node}).extra_state_attributes
        return [r["position"] for r in attrs["recent_payment_requests"]]

    assert positions([a, b, c]) == [1, 0, 2]
    assert positions([a, c, b]) == [2, 0, 1]
