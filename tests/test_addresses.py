"""Tests for following a Vestaboard across its network addresses."""

from __future__ import annotations

from unittest.mock import patch

from aiohttp import ClientConnectionError
import pytest

from custom_components.vestaboard.client import EndpointStatus, InvalidApiKeyError
from custom_components.vestaboard.config_flow import VestaboardConfigFlow
from custom_components.vestaboard.const import (
    CONF_ADDRESSES,
    CONF_ENTRY_TYPE,
    DOMAIN,
    ENTRY_TYPE_DEVICE,
)
from custom_components.vestaboard.helpers import create_client
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_IGNORE
from homeassistant.const import CONF_API_KEY, CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from . import MockConfigEntry

try:
    from pytest_homeassistant.common import async_fire_time_changed
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
except ImportError:  # Home Assistant < 2026.11
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMocker,
    )

API_KEY = "test-api-key"
WIFI_MAC, WIFI_IP = "aabbccddee01", "192.168.1.43"
WIRED_MAC, WIRED_IP = "aabbccddee02", "192.168.1.44"
NEW_IP = "192.168.1.50"

MESSAGE = [[0] * 22 for _ in range(6)]


def _url(ip: str) -> str:
    return f"http://{ip}:7000/local-api/message"


def _boards(
    aioclient_mock: AiohttpClientMocker, *answering: str, other_board: str | None = None
) -> None:
    """Make the board answer at these IPs, and nowhere else.

    other_board is the IP of another Vestaboard, which rejects the API key.
    """
    aioclient_mock.clear_requests()
    if other_board:
        aioclient_mock.get(_url(other_board), status=401, text="Invalid API key")
    for ip in answering:
        aioclient_mock.get(_url(ip), json={"message": MESSAGE})
    for ip in {WIFI_IP, WIRED_IP, NEW_IP} - set(answering):
        aioclient_mock.get(_url(ip), exc=ClientConnectionError())


async def _setup_board(
    hass: HomeAssistant, addresses: dict[str, str] | None = None
) -> MockConfigEntry:
    """Set up a board on Wi-Fi."""
    data = {
        CONF_ENTRY_TYPE: ENTRY_TYPE_DEVICE,
        CONF_HOST: WIFI_IP,
        CONF_API_KEY: API_KEY,
    }
    if addresses is not None:
        data[CONF_ADDRESSES] = addresses
    entry = MockConfigEntry(
        domain=DOMAIN, title="Kitchen board", unique_id=WIFI_MAC, data=data
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _discover(hass: HomeAssistant, mac: str, ip: str):
    """Run a DHCP discovery of the board."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_DHCP},
        data=DhcpServiceInfo(ip=ip, hostname="vestaboard", macaddress=mac),
    )
    await hass.async_block_till_done()
    return result


def _connections(hass: HomeAssistant, entry: MockConfigEntry) -> set:
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    return {
        mac for kind, mac in device.connections if kind == dr.CONNECTION_NETWORK_MAC
    }


async def test_new_connection_is_remembered_but_not_used(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A board seen on Ethernet keeps using Wi-Fi while that answers."""
    _boards(aioclient_mock, WIFI_IP, WIRED_IP)
    entry = await _setup_board(hass)
    coordinator = entry.runtime_data

    result = await _discover(hass, WIRED_MAC, WIRED_IP)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.unique_id == WIFI_MAC
    assert entry.data[CONF_HOST] == WIFI_IP
    assert entry.data[CONF_ADDRESSES] == {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP}
    assert _connections(hass, entry) == {"aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"}
    # Not reloaded
    assert entry.runtime_data is coordinator


async def test_known_connection_used_when_current_is_down(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A known connection is switched to if the current one doesn't answer."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    _boards(aioclient_mock, WIRED_IP)
    result = await _discover(hass, WIRED_MAC, WIRED_IP)

    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == WIRED_IP
    assert entry.runtime_data is coordinator
    assert coordinator.vestaboard.base_url == f"http://{WIRED_IP}:7000"


async def test_connection_in_use_follows_new_ip(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """When the connection in use gets a new IP, the board follows it."""
    _boards(aioclient_mock, WIFI_IP, NEW_IP)
    entry = await _setup_board(hass)

    await _discover(hass, WIFI_MAC, NEW_IP)

    assert entry.data[CONF_HOST] == NEW_IP
    assert entry.data[CONF_ADDRESSES] == {WIFI_MAC: NEW_IP}
    assert entry.runtime_data.vestaboard.base_url == f"http://{NEW_IP}:7000"


async def test_ignored_connection_stays_ignored(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A connection the user ignored isn't added to the board."""
    _boards(aioclient_mock, WIFI_IP, WIRED_IP)
    entry = await _setup_board(hass)
    MockConfigEntry(
        domain=DOMAIN, unique_id=WIRED_MAC, source=SOURCE_IGNORE
    ).add_to_hass(hass)

    result = await _discover(hass, WIRED_MAC, WIRED_IP)

    assert result["reason"] == "already_configured"
    assert CONF_ADDRESSES not in entry.data


async def test_other_board_is_offered(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A board that doesn't take an existing API key is a new board."""
    _boards(aioclient_mock, WIFI_IP, other_board=NEW_IP)
    entry = await _setup_board(hass)

    result = await _discover(hass, "aabbccddee99", NEW_IP)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "api_key"
    assert CONF_ADDRESSES not in entry.data


async def test_fails_over_and_back(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """Once the current address stops answering, the board moves to another."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    async def poll() -> None:
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    # Wi-Fi drops, Ethernet is up: the board stays put through the grace period
    _boards(aioclient_mock, WIRED_IP)
    await poll()
    assert entry.data[CONF_HOST] == WIFI_IP
    for _ in range(5):
        await poll()
    assert entry.data[CONF_HOST] == WIRED_IP
    assert coordinator.last_update_success
    assert entry.runtime_data is coordinator

    # Ethernet's hub is switched off and Wi-Fi is back: it moves back
    _boards(aioclient_mock, WIFI_IP)
    for _ in range(6):
        await poll()
    assert entry.data[CONF_HOST] == WIFI_IP
    assert coordinator.last_update_success


async def test_unavailable_when_no_address_answers(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """With no address answering, the board goes unavailable and stays put."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    _boards(aioclient_mock)
    for _ in range(6):
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.data[CONF_HOST] == WIFI_IP
    assert hass.states.get("image.kitchen_board").state == STATE_UNAVAILABLE


async def test_setup_uses_another_address(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A board whose address doesn't answer at startup sets up on another."""
    _boards(aioclient_mock, WIRED_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})

    assert entry.runtime_data.last_update_success
    assert entry.data[CONF_HOST] == WIRED_IP


@pytest.mark.parametrize("addresses", [None, {WIFI_MAC: WIFI_IP}])
async def test_device_lists_every_connection(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, addresses
) -> None:
    """The board's device has each MAC it's known to use."""
    _boards(aioclient_mock, WIFI_IP)
    if addresses:
        addresses = {**addresses, WIRED_MAC: WIRED_IP}
    entry = await _setup_board(hass, addresses)

    expected = {"aa:bb:cc:dd:ee:01"} | ({"aa:bb:cc:dd:ee:02"} if addresses else set())
    assert _connections(hass, entry) == expected


async def test_fails_over_from_empty_replies(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """An address that keeps answering without a message is failed over too."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    aioclient_mock.clear_requests()
    aioclient_mock.get(_url(WIFI_IP), text="")
    aioclient_mock.get(_url(WIRED_IP), json={"message": MESSAGE})
    for _ in range(6):
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.data[CONF_HOST] == WIRED_IP
    assert coordinator.last_update_success


async def test_discovery_keeps_host_changed_while_checking(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A discovery doesn't undo a host change made while it checked the board."""
    _boards(aioclient_mock, WIFI_IP, WIRED_IP, NEW_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})

    async def read_while_host_changes(hass, host, api_key):
        # Wi-Fi moved to a new IP while this discovery waited on the old one
        hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                CONF_HOST: NEW_IP,
                CONF_ADDRESSES: {WIFI_MAC: NEW_IP, WIRED_MAC: WIRED_IP},
            },
        )
        return MESSAGE

    with patch(
        "custom_components.vestaboard.config_flow.async_read_board",
        side_effect=read_while_host_changes,
    ):
        await _discover(hass, WIRED_MAC, "192.168.1.60")

    assert entry.data[CONF_HOST] == NEW_IP
    assert entry.data[CONF_ADDRESSES] == {WIFI_MAC: NEW_IP, WIRED_MAC: "192.168.1.60"}


async def test_reauth_keeps_known_addresses(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Entering a new API key doesn't forget the board's other addresses."""
    addresses = {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP}
    _boards(aioclient_mock, WIFI_IP)
    aioclient_mock.post(_url(WIFI_IP), status=201)
    entry = await _setup_board(hass, addresses)

    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "new-api-key"}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "new-api-key"
    assert entry.data[CONF_ADDRESSES] == addresses


async def test_rejected_key_tries_other_addresses(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """An address now used by another board is left for one that takes the key."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    _boards(aioclient_mock, WIRED_IP, other_board=WIFI_IP)
    freezer.tick(coordinator.update_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.data[CONF_HOST] == WIRED_IP
    assert coordinator.last_update_success
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_rejected_key_everywhere_asks_for_a_new_one(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """With no address taking the key, the user is asked for a new one."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    _boards(aioclient_mock, other_board=WIFI_IP)
    freezer.tick(coordinator.update_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.data[CONF_HOST] == WIFI_IP
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["source"] == "reauth"


async def test_failover_keeps_host_changed_while_reading(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A failover doesn't undo a host change a discovery made while it read."""
    _boards(aioclient_mock, WIRED_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data
    coordinator.data = None  # Fail over straight away, as during setup

    async def read_while_host_changes(hass, host, api_key):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: NEW_IP}
        )
        return MESSAGE

    with patch(
        "custom_components.vestaboard.coordinator.async_read_board",
        side_effect=read_while_host_changes,
    ):
        assert await coordinator._async_read_other_hosts() is None

    assert entry.data[CONF_HOST] == NEW_IP


async def test_malformed_reply_elsewhere_still_asks_for_a_new_key(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """A reply that isn't a JSON object doesn't stop the user being asked for a key."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    aioclient_mock.clear_requests()
    aioclient_mock.get(_url(WIFI_IP), status=401, text="Invalid API key")
    aioclient_mock.get(_url(WIRED_IP), text="[1, 2, 3]")
    freezer.tick(coordinator.update_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.data[CONF_HOST] == WIFI_IP
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["source"] == "reauth"


async def test_rejected_key_while_discovery_moves_board(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """A rejected key doesn't ask for a new one if a discovery moved the board."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    async def read_while_host_changes(hass, host, api_key):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: NEW_IP}
        )

    _boards(aioclient_mock, NEW_IP, other_board=WIFI_IP)
    with patch(
        "custom_components.vestaboard.coordinator.async_read_board",
        side_effect=read_while_host_changes,
    ):
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert entry.data[CONF_HOST] == NEW_IP

    # The next poll reads from the new host
    freezer.tick(coordinator.update_interval)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.last_update_success


async def test_reauth_keeps_host_chosen_meanwhile(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Reauthentication only changes the key, not a host chosen while it was open."""
    _boards(aioclient_mock, WIFI_IP, WIRED_IP)
    aioclient_mock.post(_url(WIRED_IP), status=201)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})

    result = await entry.start_reauth_flow(hass)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: WIRED_IP}
    )
    aioclient_mock.mock_calls.clear()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "new-api-key"}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "new-api-key"
    assert entry.data[CONF_HOST] == WIRED_IP
    # The new key was checked where the board is now
    validated = {str(url) for method, url, *_ in aioclient_mock.mock_calls}
    assert _url(WIRED_IP) in validated
    assert _url(WIFI_IP) not in validated


async def test_rejected_key_after_discovery_moved_board_mid_read(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer
) -> None:
    """A key rejected by the old address after a discovery moved the board."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP})
    coordinator = entry.runtime_data
    board = coordinator.vestaboard
    original_read = board.read_message

    async def rejected_after_move(*args, **kwargs):
        # A discovery moves the board while the read to the old address waits
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_HOST: NEW_IP}
        )
        raise InvalidApiKeyError

    # The old address now belongs to another board
    _boards(aioclient_mock, other_board=WIFI_IP)
    with patch.object(board, "read_message", side_effect=rejected_after_move):
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    _boards(aioclient_mock, NEW_IP)
    with patch.object(board, "read_message", side_effect=original_read):
        freezer.tick(coordinator.update_interval)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.last_update_success


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("[1, 2, 3]", None, EndpointStatus.UNKNOWN),
        ('{"message": []}', '{"message": []}', EndpointStatus.UNKNOWN),
        ('{"message": []}', None, EndpointStatus.VALID),
    ],
    ids=["not-an-object", "still-empty", "empty-then-message"],
)
async def test_check_endpoint(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    first: str,
    second: str | None,
    expected: EndpointStatus,
) -> None:
    """Validation only accepts an address that returns a board message."""
    aioclient_mock.get(_url(NEW_IP), text=first)
    aioclient_mock.post(_url(NEW_IP), status=201)
    client = await create_client(hass, {CONF_HOST: NEW_IP, CONF_API_KEY: API_KEY})

    writes = []

    async def read_again(*args, **kwargs):
        writes.extend(call for call in aioclient_mock.mock_calls if call[0] == "POST")
        aioclient_mock.clear_requests()
        aioclient_mock.post(_url(NEW_IP), status=201)
        if second is None:
            aioclient_mock.get(_url(NEW_IP), json={"message": MESSAGE})
        else:
            aioclient_mock.get(_url(NEW_IP), text=second)

    with patch("custom_components.vestaboard.client.asyncio.sleep", read_again):
        assert await client.check_endpoint() is expected

    # Something that isn't a Vestaboard reply is never written to
    assert bool(writes) is (first != "[1, 2, 3]")


async def test_reauth_checks_again_if_board_moves_while_checking(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A new key is only saved with a host it was checked at."""
    _boards(aioclient_mock, WIFI_IP, WIRED_IP)
    aioclient_mock.post(_url(WIFI_IP), status=201)
    aioclient_mock.post(_url(WIRED_IP), status=201)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})

    checked = []
    original = VestaboardConfigFlow.validate_client

    async def validate_while_board_moves(flow, *args, **kwargs):
        checked.append(flow.host)
        errors = await original(flow, *args, **kwargs)
        if len(checked) == 1:
            # A discovery moves the board while the key is being checked
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_HOST: WIRED_IP}
            )
        return errors

    result = await entry.start_reauth_flow(hass)
    with patch.object(
        VestaboardConfigFlow, "validate_client", validate_while_board_moves
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "new-api-key"}
        )
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert checked == [WIFI_IP, WIRED_IP]
    assert entry.data[CONF_HOST] == WIRED_IP
    assert entry.data[CONF_API_KEY] == "new-api-key"


async def test_poll_reads_from_newly_saved_host(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A poll reads from the saved host even before the client was pointed there."""
    _boards(aioclient_mock, WIFI_IP)
    entry = await _setup_board(hass, {WIFI_MAC: WIFI_IP, WIRED_MAC: WIRED_IP})
    coordinator = entry.runtime_data

    # Saved, but the update listener hasn't pointed the client there yet
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_HOST: WIRED_IP}
    )
    await hass.async_block_till_done()
    coordinator.vestaboard.base_url = f"http://{WIFI_IP}:7000"
    _boards(aioclient_mock, WIRED_IP, other_board=WIFI_IP)
    await coordinator.async_refresh()

    assert coordinator.last_update_success
    assert coordinator.vestaboard.base_url == f"http://{WIRED_IP}:7000"
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
