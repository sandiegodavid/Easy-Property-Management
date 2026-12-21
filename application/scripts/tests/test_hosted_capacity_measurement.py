"""Collector and artifact failures must not become false capacity/admission claims."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

from app.modules.host_agent.application.capacity import (
    CandidateCapacityProfile,
    OperatorBudget,
    Resources,
)
from app.modules.host_agent.application.dispatch import ResourceLimits, TreeLimits
from app.modules.host_agent.infrastructure.container_policy import RuntimeProfile, policy_hash

ROOT = Path(__file__).resolve().parents[2] / "deploy/hosted-mvp/gcp"
HEADER = "Project,BlockUsed,BlockHardLimit,FileUsed,FileHardLimit\n"
KIB = 1024
LINUX_EDQUOT = 122
LINUX_EAGAIN = 11
LINUX_EMFILE = 24


def test_kernel_retained_limits_and_rounding_are_counted_not_just_live_use():
    parse = runpy.run_path(str(ROOT / "capacity_observer.py"))["quota_commitments"]
    rows = parse(HEADER + "#0,20,0,10,0\n#10,9,8,2,16\n#11,0,100,1,20\n", {11})
    assert len(rows) == 1
    assert rows[0].state == "retained"
    assert rows[0].reserved.data_bytes == 9 * KIB
    assert rows[0].reserved.data_inodes > rows[0].observed.data_inodes


@pytest.mark.parametrize(
    "text,excluded",
    [
        ("#10,0,8,0,16\n#10,0,8,0,16\n", set()),
        ("#10,-1,8,0,16\n", set()),
        ("#4294967296,0,8,0,16\n", set()),
        ("#10,0,8,0,16\n", {11}),
    ],
)
def test_invalid_or_missing_kernel_project_cannot_yield_a_complete_snapshot(text, excluded):
    parse = runpy.run_path(str(ROOT / "capacity_observer.py"))["quota_commitments"]
    with pytest.raises(ValueError):
        parse(HEADER + text, excluded)


def test_unbounded_nonempty_project_remains_unknown():
    parse = runpy.run_path(str(ROOT / "capacity_observer.py"))["quota_commitments"]
    assert parse(HEADER + "#10,1,0,1,0\n", set())[0].reserved is None


def fixture():
    runtime = RuntimeProfile(
        architecture="amd64",
        apparmor_sha256="a" * 64,
        memory_bytes=64 * 1024 * 1024,
        cpu_millicores=100,
        pids=16,
        file_descriptors=64,
        log_bytes=1024 * 1024,
        log_files=2,
    )
    tree = TreeLimits(byte_ceiling=1025, inode_ceiling=10)
    budget = OperatorBudget(
        trees=ResourceLimits(workspace=tree, control=tree, scratch=tree),
        memory_bytes=runtime.memory_bytes,
        cpu_millicores=100,
        pids=16,
        shared_memory_bytes=1024 * 1024,
        log_bytes=runtime.log_bytes,
        log_files=2,
        boot_metadata_bytes=1024,
        boot_metadata_inodes=10,
    )
    profile = CandidateCapacityProfile(
        reference="synthetic-profile",
        revision=1,
        measurement_sha256="b" * 64,
        source_sha256="c" * 64,
        runtime_policy_sha256=policy_hash(runtime),
        maximum_observation_age_ms=100,
        shared_reserve=Resources(memory_bytes=10, boot_bytes=10),
        recovery_reserve=Resources(data_bytes=10, data_inodes=10),
    )
    sample = dict(memory_max=str(runtime.memory_bytes), pids_max="16", cpu_max="10000 100000")
    projects = {
        role: dict(hard_bytes=2048, hard_inodes=10) for role in ("workspace", "control", "scratch")
    }
    stages = [
        dict(
            population=count,
            kind=kind,
            results=[dict(requests=1, p95_ms=1.0, backup_bytes=1)] * count,
            host=[{}],
            runtimes=[[sample] * count],
            projects=[projects] * count,
        )
        for count in (2, 5, 6)
        for kind in ("empty", "loaded")
    ]
    fault = dict(
        workspace=dict(errno=LINUX_EDQUOT, wal_failure_preserved_acknowledged_row=True),
        control_bytes=LINUX_EDQUOT,
        scratch_bytes=LINUX_EDQUOT,
        deleted_open=LINUX_EDQUOT,
        inodes=dict(errno=LINUX_EDQUOT),
        pids=dict(errno=LINUX_EAGAIN),
        descriptors=dict(errno=LINUX_EMFILE),
        shared_memory_readonly=True,
        bounded_memory_child_killed=True,
        application_survived_faults_ms=1.0,
    )
    stages.append(
        dict(
            population=6,
            kind="fault",
            results=[fault] * 6,
            host=[{}],
            runtimes=[[sample] * 6],
            projects=[projects] * 6,
        )
    )
    record = dict(
        status="measured_candidate_pass",
        operator_image_id="sha256:" + "d" * 64,
        stop_failures=[],
        source_sha256=profile.source_sha256,
        allocations=[dict(allocation=dict(limits=budget.trees.model_dump()))] * 6,
        runtime_profile=runtime.model_dump(),
        stages=stages,
        unmeasured_trial_reserves=dict(
            shared=profile.shared_reserve.model_dump(),
            recovery=profile.recovery_reserve.model_dump(),
        ),
    )
    return record, profile, budget, runtime


def test_candidate_artifact_binds_evidence_and_remains_non_admitting():
    module = runpy.run_path(str(ROOT / "capacity_profile.py"))
    record, profile, budget, runtime = fixture()
    evidence = json.dumps(record).encode()
    result = module["candidate_document"](evidence, profile, budget, runtime)
    validated = module["validate_document"](
        result,
        evidence,
        expected_source=profile.source_sha256,
        expected_policy=profile.runtime_policy_sha256,
        expected_operator_image_id=record["operator_image_id"],
    )
    with pytest.raises(ValueError, match="identity changed"):
        module["validate_document"](
            result,
            evidence,
            expected_source=profile.source_sha256,
            expected_policy=profile.runtime_policy_sha256,
            expected_operator_image_id="sha256:" + "e" * 64,
        )
    assert validated.acceptance == "measured_candidate"
    assert result["admission_enabled"] is False
    with pytest.raises(ValueError, match="identity changed"):
        module["validate_document"](
            result,
            evidence + b" ",
            expected_source=profile.source_sha256,
            expected_policy=profile.runtime_policy_sha256,
            expected_operator_image_id=record["operator_image_id"],
        )


@pytest.mark.parametrize(
    "change",
    [
        {"status": "running"},
        {"stop_failures": ["unknown"]},
        {"stages": []},
        {"operator_image_id": "latest"},
    ],
)
def test_partial_or_cleanup_failed_evidence_never_publishes(change):
    module = runpy.run_path(str(ROOT / "capacity_profile.py"))
    record, profile, budget, runtime = fixture()
    with pytest.raises(ValueError):
        module["candidate_document"](json.dumps(record | change).encode(), profile, budget, runtime)


def test_changed_reserve_and_permissive_document_are_rejected():
    module = runpy.run_path(str(ROOT / "capacity_profile.py"))
    record, profile, budget, runtime = fixture()
    evidence = json.dumps(record).encode()
    with pytest.raises(ValueError, match="Reserves"):
        module["candidate_document"](
            evidence,
            profile.model_copy(update={"recovery_reserve": Resources(data_bytes=1, data_inodes=1)}),
            budget,
            runtime,
        )
    document = module["candidate_document"](evidence, profile, budget, runtime)
    for change in ({"admission_enabled": True}, {"version": True}, {"extra": False}):
        changed = deepcopy(document) | change
        with pytest.raises(ValueError):
            module["validate_document"](
                changed,
                evidence,
                expected_source=profile.source_sha256,
                expected_policy=profile.runtime_policy_sha256,
                expected_operator_image_id=record["operator_image_id"],
            )


@pytest.mark.parametrize("change", ["fault", "cgroup", "quota", "workload", "runtime", "budget"])
def test_incomplete_faults_and_mismatched_measured_limits_cannot_publish(change):
    module = runpy.run_path(str(ROOT / "capacity_profile.py"))
    record, profile, budget, runtime = fixture()
    record = deepcopy(record)
    if change == "fault":
        record["stages"][-1]["results"][0]["bounded_memory_child_killed"] = False
    elif change == "cgroup":
        record["stages"][0]["runtimes"][0][0]["memory_max"] = "max"
    elif change == "quota":
        record["stages"][0]["projects"][0]["scratch"]["hard_bytes"] = 1024
    elif change == "workload":
        record["stages"][0]["results"][0]["requests"] = 0
    elif change == "runtime":
        record["runtime_profile"]["pids"] = 32
    else:
        record["allocations"][0]["allocation"]["limits"]["workspace"]["byte_ceiling"] = 2049
    with pytest.raises(ValueError):
        module["candidate_document"](json.dumps(record).encode(), profile, budget, runtime)


def test_failed_workload_preserves_original_error_and_attempts_every_stop(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    module = runpy.run_path(str(ROOT / "measure_capacity.py"))
    measurement = module["Measurement"].__new__(module["Measurement"])
    stopped = []

    def stop(identity):
        stopped.append(identity)
        if identity == "first":
            raise OSError("synthetic stop failure")

    def workload():
        raise ValueError("synthetic original failure")

    measurement.root = tmp_path
    measurement.rows = [(None, "first"), (None, "second")]
    measurement.record = dict(status="running")
    measurement.engine = SimpleNamespace(stop=stop, inspect=lambda _: {"State": {"Running": False}})
    measurement.workloads = workload
    monkeypatch.setattr(
        module["subprocess"], "run", lambda *a, **kw: SimpleNamespace(stdout="", stderr="")
    )
    with pytest.raises(ExceptionGroup) as caught:
        measurement.run()
    assert stopped == ["first", "second"]
    assert isinstance(caught.value.exceptions[0], ValueError)
    saved = json.loads((tmp_path / "progress.json").read_text())
    assert saved["error_type"] == "ValueError"
    assert saved["status"] == "cleanup_incomplete"
    assert not (tmp_path / "candidate-profile.json").exists()


def test_capacity_requires_exact_local_linux_operator_image(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    resolve = runpy.run_path(str(ROOT / "measure_capacity.py"))["pinned_operator_image"]
    pin = "sha256:" + "a" * 64
    image = dict(Id=pin, Os="linux", Architecture="amd64")

    def inspect(*args):
        assert args == ("docker", "image", "inspect", pin)
        return json.dumps([image])

    monkeypatch.setitem(resolve.__globals__, "call", inspect)
    for invalid in ("", "operator:latest", pin[:-1], pin + "\n"):
        with pytest.raises(ValueError):
            resolve(invalid)
    assert resolve(pin) == image
    for change in (dict(Id="sha256:" + "b" * 64), dict(Architecture="arm64")):
        with monkeypatch.context() as patch:
            for key, value in change.items():
                patch.setitem(image, key, value)
            with pytest.raises(ValueError):
                resolve(pin)


@pytest.mark.parametrize("case", ["match", "wrong_base", "failed_build"])
def test_capacity_fixture_uses_only_pinned_layers_and_releases_tag(tmp_path, monkeypatch, case):
    monkeypatch.syspath_prepend(str(ROOT))
    module = runpy.run_path(str(ROOT / "measure_capacity.py"))
    pin = "sha256:" + "a" * 64
    monkeypatch.setenv("EPM_CAPACITY_OPERATOR_IMAGE_ID", pin)
    measurement = module["Measurement"].__new__(module["Measurement"])
    measurement.root = tmp_path
    measurement.record = {}
    calls = []

    def docker(*args):
        calls.append(args)
        if args[1:3] == ("image", "inspect"):
            if args[3] == pin:
                return json.dumps(
                    [
                        dict(
                            Id=pin,
                            Os="linux",
                            Architecture="amd64",
                            RootFS=dict(Layers=["operator"]),
                        )
                    ]
                )
            base = "other" if case == "wrong_base" else "operator"
            return json.dumps([dict(Id="sha256:" + "b" * 64, RootFS=dict(Layers=[base, "actor"]))])
        if args[1] == "build":
            assert "--network=none" in args
            if case == "failed_build":
                raise RuntimeError("Build failed")

    monkeypatch.setitem(measurement.build_image.__globals__, "call", docker)
    if case == "match":
        assert measurement.build_image() == "b" * 64
    elif case == "wrong_base":
        with pytest.raises(ValueError, match="layers"):
            measurement.build_image()
    else:
        with pytest.raises(RuntimeError, match="Build failed"):
            measurement.build_image()
    assert measurement.record["operator_image_id"] == pin
    tag = "epm-capacity-base:" + tmp_path.name
    assert ("docker", "tag", pin, tag) in calls
    assert ("docker", "image", "rm", tag) in calls


@pytest.mark.parametrize("resource", ["memory", "boot", "data"])
def test_host_abort_reports_the_exhausted_reserve_without_lowering_it(monkeypatch, resource):
    monkeypatch.syspath_prepend(str(ROOT))
    host = runpy.run_path(str(ROOT / "measure_capacity.py"))["host"]
    gib = 1024**3
    available = {"memory": gib, "boot": 2 * gib, "data": 2 * gib}
    monkeypatch.setitem(host.__globals__, "memory", lambda: {"MemAvailable": available["memory"]})

    def filesystem(path):
        return {"available_bytes": available["boot" if path == Path("/") else "data"]}

    monkeypatch.setitem(host.__globals__, "filesystem", filesystem)
    available[resource] -= 1
    with pytest.raises(
        RuntimeError, match=f"reserve reached for {resource}: {available[resource]}"
    ):
        host()


def test_reserve_abort_retains_failed_sample_after_containment(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    module = runpy.run_path(str(ROOT / "measure_capacity.py"))
    measurement = module["Measurement"].__new__(module["Measurement"])
    measurement.rows = []
    measurement.root = tmp_path
    measurement.record = {}

    def abort():
        raise module["ReserveAbort"]("memory", 900, 1024)

    measurement.workloads = abort
    with pytest.raises(RuntimeError, match="reserve reached for memory"):
        measurement.run()
    failed = json.loads((tmp_path / "progress.json").read_bytes())
    assert failed["status"] == "failed"
    assert failed["stop_failures"] == []
    assert failed["abort_reserve"] == dict(
        resource="memory", available_bytes=900, minimum_bytes=1024
    )
    assert not (tmp_path / "candidate-profile.json").exists()


def test_reliability_requires_three_fault_rounds_and_loaded_recovery_after_each():
    validate = runpy.run_path(str(ROOT / "capacity_profile.py"))["validate_measurement"]
    record, _, budget, runtime = fixture()
    record["reliability"] = True
    stages = record["stages"]
    fault = stages.pop()
    loaded = stages[-1]
    stages.extend([fault, loaded] * 3)
    validate(record, budget, runtime)
    for index in range(6, 12):
        with pytest.raises(ValueError, match="fault and recovery sequence"):
            validate(record | {"stages": stages[:index] + stages[index + 1 :]}, budget, runtime)
    broken = deepcopy(loaded)
    broken["results"][0]["backup_bytes"] = 0
    stages[-1] = broken
    with pytest.raises(ValueError, match="SQLite backup"):
        validate(record, budget, runtime)


def test_balloon_observation_never_credits_reclaimed_memory(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    module = runpy.run_path(str(ROOT / "measure_capacity.py"))
    host = module["host"]
    counters = module["balloon_counters"]
    monkeypatch.setitem(host.__globals__, "read_pairs", lambda _: {})
    assert counters() is None
    monkeypatch.setitem(
        host.__globals__,
        "read_pairs",
        lambda _: dict(nr_balloon_pages=500000, balloon_inflate=550000, balloon_deflate=50000),
    )
    observation = counters()
    assert observation["bytes"] == 500000 * module["os"].sysconf("SC_PAGE_SIZE")
    monkeypatch.setitem(
        host.__globals__, "memory", lambda: dict(MemAvailable=KIB, balloon=observation)
    )
    monkeypatch.setitem(host.__globals__, "filesystem", lambda _: dict(available_bytes=4 * 1024**3))
    with pytest.raises(module["ReserveAbort"]) as caught:
        host()
    assert caught.value.observation["memory"]["balloon"] == observation
    assert caught.value.observation["available_bytes"] == KIB


def sustained_record():
    record, _, budget, runtime = fixture()
    record["sustained"] = True
    loaded = record["stages"][-2]
    sustained = deepcopy(loaded)
    sustained["kind"] = "sustained"
    window = dict(requests=3, backup_bytes=100, p95_ms=3.0, elapsed_seconds=60.5)
    sustained["results"] = [
        dict(start=i / 10, end=605 + i / 10, windows=[window.copy() for _ in range(10)])
        for i in range(6)
    ]
    record["stages"].insert(-1, sustained)
    record["stages"].append(deepcopy(loaded))
    return record, budget, runtime


def test_sustained_six_operators_and_recovery_are_required():
    validate = runpy.run_path(str(ROOT / "capacity_profile.py"))["validate_measurement"]
    record, budget, runtime = sustained_record()
    validate(record, budget, runtime)
    for index in (-3, -2, -1):
        shortened = deepcopy(record)
        shortened["stages"].pop(index)
        with pytest.raises(ValueError, match="fault and recovery sequence"):
            validate(shortened, budget, runtime)


@pytest.mark.parametrize(
    "failure", ["count", "short", "no_backup", "no_reads", "skew", "nan", "recovery"]
)
def test_sustained_window_rejects_incomplete_evidence(failure):
    validate = runpy.run_path(str(ROOT / "capacity_profile.py"))["validate_measurement"]
    record, budget, runtime = sustained_record()
    actor = record["stages"][-3]["results"][5]
    window = actor["windows"][4]
    if failure == "count":
        actor["windows"].pop()
    elif failure == "short":
        window["elapsed_seconds"] = 59
    elif failure == "no_backup":
        window["backup_bytes"] = 0
    elif failure == "no_reads":
        window["requests"] = 0
    elif failure == "skew":
        actor.update(start=10, end=615)
    elif failure == "nan":
        actor["end"] = float("nan")
    else:
        record["stages"][-1]["results"][0]["requests"] = 0
    with pytest.raises(ValueError):
        validate(record, budget, runtime)
