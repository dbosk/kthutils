"""Recorded-service tests: offline replay by default, `--live` to detect drift.

Adapted from the template of the `testing` skill, together with
vcr_support.py.  The tangled test modules (test_*.py) come from the .nw
files in src/kthutils; this file and vcr_support.py are plain files.
pyproject.toml blocks the network for replay (`addopts`).

The project adds two kinds of fixtures at the end of the file:

    isolation             the session (from the import of this file on) and
                          every test get their own typerconf configuration
                          (TYPERCONF_FILE) and keyring, and tests see no
                          STAYAWHILE_*/ONEDRIVE_*/KTH_* variables, so the
                          developer's own setup can neither change a result
                          nor be written to; code that reads the
                          configuration during collection shares the
                          session's file, and finds no keyring; ladok3's own
                          config and LADOK_* variables are not isolated,
                          since the sessions log in with them
    KTH sessions          `kth_session` builds a module's session from the
                          stored KTH credentials, or skips the test; under
                          --live, ladok3's credentials are read once from
                          the developer's keyring for all of them

Modes:

    pytest                                   replay committed cassettes, offline
    pytest --live                            run against the real service, re-record
                                             into a temp dir, compare shapes with the
                                             committed cassettes (values never shown)
    pytest --live --live-writes              also run tests marked `mutates`
    make -C tests live / live-writes / kth_live   the same through make
    pytest --record-mode=once -k test_new    record a new test's cassette
    pytest --record-mode=rewrite -k test_x   deliberately re-record after drift

Recording (any mode but replay) needs TEST_PSEUDONYM_KEY set to a secret
that stays out of the repo (e.g. in the keyring or a password manager).
Keep it stable: the same key gives the same pseudonyms, so re-recordings
produce small, reviewable diffs.

Markers:

    live                  needs the real service; skipped unless --live
    mutates               changes state on the service (POST, PUT, DELETE);
                          replayed normally, skipped under --live unless
                          --live-writes, and then only against a sandbox
    synthetic_text(*keys) these free-text fields hold synthetic sandbox prose;
                          record them verbatim instead of redacting them
"""

import hashlib
import os
import shutil
import sys
from pathlib import Path

import pytest

# Import the helper next to this file, also when tests/ is a package or
# pytest runs with --import-mode=importlib.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vcr_support  # noqa: E402

SERVICE_TOKEN_ENV = "STAYAWHILE_API_KEY"
# Read once, before the isolation fixtures below remove the variable from
# every test's environment.
LIVE_SERVICE_TOKEN = os.environ.get(SERVICE_TOKEN_ENV)
LIVE_MARKER_FILE = ".pytest-live-cassettes"  # only directories holding it are wiped
SCAN_ALLOW_FILE = "scan-allow.txt"  # known false positives of the leak scan


def record_mode_of(config):
    return config.getoption("--record-mode") or "none"


def pytest_addoption(parser):
    group = parser.getgroup("live", "live service checks")
    group.addoption("--live", action="store_true",
                    help="run recorded tests against the real service and "
                         "report cassette drift")
    group.addoption("--live-dir", default=None,
                    help="where --live writes fresh cassettes; give it as "
                         "--live-dir=PATH (default: a private directory under the temp dir)")
    group.addoption("--live-writes", action="store_true",
                    help="under --live, also run tests marked `mutates`")


def pytest_configure(config):
    for line in ("live: needs the real service; skipped unless --live",
                 "mutates: changes state on the service; skipped under --live "
                 "unless --live-writes",
                 "synthetic_text(*keys): record these free-text fields verbatim"):
        config.addinivalue_line("markers", line)
    config._recorded_dirs = set()
    if config.getoption("--live"):
        use_the_developers_ladok3_credentials()
        # Set the options themselves, not only the fixtures: the network
        # block of pytest-recording reads the options, and live tests
        # without a cassette must reach the service too.
        config.option.record_mode = "all"
        config.option.block_network = False
        root = Path(str(config.rootpath))
        tag = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:10]
        config._live_dir = Path(config.getoption("--live-dir") or vcr_support.private_dir()
                                / f"{root.name}-{tag}-live-cassettes").resolve()
        prepare_live_dir(config._live_dir, root.resolve())
    if record_mode_of(config) != "none" and not os.environ.get(vcr_support.KEY_ENV):
        pytest.exit(f"refusing to record: set {vcr_support.KEY_ENV} so that "
                    "personal data is pseudonymized", returncode=2)


def prepare_live_dir(live_dir: Path, root: Path):
    """Empty the live directory, but only one that an earlier live run made.

    A stale run must not mask drift, yet a mistyped --live-dir must never
    delete a project: refuse anything that is not empty and not ours.
    """
    if live_dir == root or live_dir in root.parents:
        pytest.exit(f"refusing --live-dir={live_dir}: it contains the project", returncode=2)
    if live_dir.exists() and any(live_dir.iterdir()):
        if not (live_dir / LIVE_MARKER_FILE).exists():
            pytest.exit(f"refusing to empty --live-dir={live_dir}: it has files that "
                        "an earlier live run did not write", returncode=2)
        shutil.rmtree(live_dir)
    live_dir.mkdir(parents=True, exist_ok=True)
    (live_dir / LIVE_MARKER_FILE).write_text("written by pytest --live; safe to delete\n")


def pytest_collection_modifyitems(config, items):
    live = config.getoption("--live")
    skip_live = pytest.mark.skip(reason="live-only test; run with --live")
    skip_write = pytest.mark.skip(
        reason="changes the service; run with --live --live-writes against a sandbox")
    for item in items:
        if not live and "live" in item.keywords:
            item.add_marker(skip_live)
        if live and "mutates" in item.keywords and not config.getoption("--live-writes"):
            item.add_marker(skip_write)


@pytest.fixture(scope="session")
def recording(record_mode):
    return record_mode != "none"


@pytest.fixture(scope="module")
def vcr_cassette_dir(request):
    module = Path(request.node.path)
    committed = module.parent / "cassettes" / module.stem
    config = request.config
    if config.getoption("--live"):
        relative = committed.relative_to(config.rootpath)
        target = config._live_dir / relative
        config._recorded_dirs.add((committed, target))
        return str(target)
    if record_mode_of(config) != "none":
        config._recorded_dirs.add((committed, committed))
    return str(committed)


@pytest.fixture(scope="session")
def pseudonymizer(request, recording):
    key = os.environ.get(vcr_support.KEY_ENV, "")  # checked in pytest_configure
    originals = Path(os.environ.get(vcr_support.ORIGINALS_ENV)
                     or vcr_support.default_originals_path(request.config.rootpath))
    request.config._originals_path = originals
    # Replay never writes a cassette, so its key only has to be non-empty.
    return vcr_support.Pseudonymizer((key or "replay-only").encode(),
                                     originals if recording else None)


@pytest.fixture
def vcr_config(request, pseudonymizer):
    marker = request.node.get_closest_marker("synthetic_text")
    pseudonymizer.keep_text = {k.lower() for k in marker.args} if marker else set()
    yield pseudonymizer.vcr_config()
    pseudonymizer.keep_text = set()


@pytest.fixture(autouse=True)
def cassette_fully_played(vcr, recording):
    """In replay, every recorded request must be made again.

    Otherwise a test that skips a DELETE or its cleanup still passes.
    """
    yield
    if vcr is not None and not recording and not vcr.all_played:
        unplayed = [f"{r.method} {r.path}" for i, r in enumerate(vcr.requests)
                    if not vcr.play_counts[i]]
        pytest.fail(f"{len(unplayed)} recorded request(s) not made in replay: "
                    + ", ".join(unplayed), pytrace=False)


@pytest.fixture(scope="session")
def service_token(recording):
    """The real credential when talking to the service, a dummy in replay.

    Authorization headers are filtered from cassettes and not used for
    matching, so replay works without any secret on the machine.
    """
    if not recording:
        return "replay-token"
    token = LIVE_SERVICE_TOKEN
    if not token:
        pytest.skip(f"{SERVICE_TOKEN_ENV} not set; cannot reach the service")
    return token


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    pairs = getattr(config, "_recorded_dirs", set())
    if not pairs:
        return
    reporter = config.pluginmanager.get_plugin("terminalreporter")

    def write(message, **markup):
        if reporter:
            reporter.write_line(message, **markup)
        else:
            print(message)

    originals = vcr_support.Needles(
        vcr_support.read_list(getattr(config, "_originals_path", None)))
    allow = vcr_support.read_list(Path(__file__).resolve().parent / SCAN_ALLOW_FILE)

    leaks = []
    for _, written in sorted(pairs):
        for f in vcr_support.iter_files([written]):
            if f.name != LIVE_MARKER_FILE:
                leaks += [(f, where, kind, hit)
                          for where, kind, hit in vcr_support.scan_file(
                              f, originals, allow=allow)]
    if leaks:
        write("PRIVACY: recorded cassettes contain personal data or secrets "
              "(values redacted below). Extend the key lists in vcr_support.py "
              "or the scrubbing, delete the cassettes, and record again.", red=True)
        for f, where, kind, hit in leaks:
            write(f"  {f}:{where}: {kind} {hit}")
        session.exitstatus = 1

    if config.getoption("--live"):
        drift = []
        for committed, live in sorted(pairs):
            if committed.exists() and live.exists():
                drift += vcr_support.compare_directories(committed, live)
        hard = [f for f in drift if f[0] == "drift"]
        for sev, name, key, msg in drift:
            if msg != "not re-recorded in the live run":
                write(f"  {sev}: {name} {key}: {msg}", red=sev == "drift")
        if hard:
            write("DRIFT: the service no longer matches the committed cassettes. "
                  "Fix the code if needed, then re-record the affected tests with "
                  "--record-mode=rewrite -k <test> and review the diff.", red=True)
            session.exitstatus = 1
        else:
            write(f"live: no structural drift ({config._live_dir})", green=True)


# --- Project fixtures --------------------------------------------------

import atexit  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402

import keyring  # noqa: E402
import keyring.backends.fail  # noqa: E402
import keyrings.alt.file  # noqa: E402
import typerconf  # noqa: E402

import kthutils  # noqa: E402,F401  (names the application: set_app_name)

# Variables through which the developer's own setup reaches the code under
# test.  A test that needs one sets it with monkeypatch.setenv.
SERVICE_ENVIRONMENT = ("STAYAWHILE_API_KEY", "STAYAWHILE_BASE_URL",
                       "ONEDRIVE_BASE_URL", "KTH_LOGIN", "KTH_PASSWD")
NO_KEYRING = "keyring.backends.fail.Keyring"


def typerconf_paths(directory):
    """Return the config file and the stand-in for typerconf.dirs of a
    configuration of its own in `directory`.

    typerconf 3 resolves its file at each read: TYPERCONF_FILE wins over
    ~/.config/kthutils/config.json.  kthutils keeps other state in
    typerconf.dirs.user_data_dir (kthutils forms next), so the stand-in
    gives that a directory of its own too, and keeps the application's
    name, which names the keyring's service.
    """
    directory = Path(directory)
    config_dir = directory / "typerconf-config"
    data_dir = directory / "typerconf-data"
    config_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    dirs = types.SimpleNamespace(
        appname=typerconf.dirs.appname,
        user_config_dir=str(config_dir),
        user_data_dir=str(data_dir),
        user_cache_dir=str(directory / "typerconf-cache"),
        user_log_dir=str(directory / "typerconf-log"))
    return config_dir / "config.json", dirs


# Some code reads the configuration when it is imported, before any fixture
# can run.  So the whole session first gets a configuration of its own, and
# no keyring at all, now, before the test modules are imported.  The
# developer's keyring is kept aside for one use: a live run reads ladok3's
# credentials from it (use_the_developers_ladok3_credentials, below).
DEVELOPERS_KEYRING = keyring.get_keyring()
SESSION_TYPERCONF_DIR = Path(tempfile.mkdtemp(prefix="kthutils-tests-"))
atexit.register(shutil.rmtree, SESSION_TYPERCONF_DIR, ignore_errors=True)
SESSION_CONF_FILE, typerconf.dirs = typerconf_paths(SESSION_TYPERCONF_DIR)
os.environ["TYPERCONF_FILE"] = str(SESSION_CONF_FILE)
os.environ["PYTHON_KEYRING_BACKEND"] = NO_KEYRING
keyring.set_keyring(keyring.backends.fail.Keyring())


def use_the_developers_ladok3_credentials():
    """Under --live, give every KTH session the credentials ladok3 keeps.

    The sessions call `ladok3.cli.load_credentials`, which may read the
    system's keyring, and no test has that keyring: the module-scoped
    session fixtures see the session's none, a test body its own empty
    one.  So a live run reads the credentials once, here, with the
    developer's keyring in place for that one call, and every later call
    returns them.  Without credentials nothing changes, and the tests that
    need a KTH session skip (`kth_session`)."""
    import ladok3.cli

    keyring.set_keyring(DEVELOPERS_KEYRING)
    try:
        credentials = ladok3.cli.load_credentials()
    except Exception:
        return
    finally:
        keyring.set_keyring(keyring.backends.fail.Keyring())
    ladok3.cli.load_credentials = lambda *args, **kwargs: credentials


@pytest.fixture(autouse=True)
def isolated_typerconf(tmp_path, monkeypatch):
    """Give each test an empty typerconf configuration of its own."""
    conf_file, dirs = typerconf_paths(tmp_path)
    monkeypatch.setenv("TYPERCONF_FILE", str(conf_file))
    monkeypatch.setattr(typerconf, "dirs", dirs)
    yield conf_file


@pytest.fixture(autouse=True)
def isolated_keyring(tmp_path, monkeypatch):
    """Give each test a keyring of its own, a plain file in `tmp_path`.

    A child process gets none (PYTHON_KEYRING_BACKEND), so that nothing a
    test starts reaches the developer's keyring."""
    backend = keyrings.alt.file.PlaintextKeyring()
    backend.file_path = str(tmp_path / "keyring.cfg")
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", NO_KEYRING)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def isolated_service_environment(monkeypatch):
    """Remove the developer's service settings from the environment."""
    for name in SERVICE_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def kth_session():
    """Return a function that builds a KTH session or skips the test.

    The sessions log in lazily with the credentials stored for ladok3, but
    their constructors already load those credentials.  Built at import,
    as the test modules used to, a missing credential aborted the
    collection of the whole module, offline tests included.
    """
    def build(factory):
        try:
            return factory()
        except (RuntimeError, KeyError, SystemExit) as err:
            pytest.skip(f"no KTH credentials ({type(err).__name__})")
    return build
