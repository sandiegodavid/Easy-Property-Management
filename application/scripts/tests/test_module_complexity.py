"""The independent W0 check must see new violations even under module ignores."""

import subprocess

from scripts import check_module_complexity as check


def test_existing_reduced_and_new_module_complexity(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "ROOT", tmp_path)
    path = tmp_path / check.MODULES / "example.py"
    path.parent.mkdir(parents=True)
    path.write_text("def example(a,b,c,d,e,f): pass\n")
    for args in (
        ("init", "-q"),
        ("add", "."),
        (
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "user.name=Test",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "baseline",
        ),
    ):
        subprocess.run(["git", *args], check=True, cwd=tmp_path)
    assert not check.compare("HEAD")
    path.write_text("def example(a,b,c,d,e,f,g): pass\n")
    assert check.compare("HEAD") == {(path.relative_to(tmp_path), "PLR0913"): 1}
    path.write_text("def example(a): pass\n")
    new = path.with_name("new.py")
    new.write_text("def example(a,b,c,d,e,f): pass\n")
    assert check.compare("HEAD") == {(new.relative_to(tmp_path), "PLR0913"): 1}


def test_zero_enforcement_rejects_any_module_complexity_violation(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "ROOT", tmp_path)
    path = tmp_path / check.MODULES / "example.py"
    path.parent.mkdir(parents=True)
    path.write_text("def clean(a, b, c): pass\n")
    assert not check.check_zero()
    path.write_text("def too_many(a, b, c, d, e, f): pass\n")
    assert check.check_zero() == {(path.relative_to(tmp_path), "PLR0913"): 1}
