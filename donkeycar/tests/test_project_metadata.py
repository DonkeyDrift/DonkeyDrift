from configparser import ConfigParser
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def read_text(path):
    return path.read_text(encoding="utf-8")


def read_setup_metadata():
    parser = ConfigParser()
    parser.read(PROJECT_ROOT / "setup.cfg", encoding="utf-8")
    return parser["metadata"]


def test_license_uses_apache_2_as_primary_project_license():
    license_text = read_text(PROJECT_ROOT / "LICENSE")

    assert "Apache License" in license_text
    assert "Version 2.0" in license_text


def test_upstream_donkeycar_mit_license_is_preserved():
    mit_license = PROJECT_ROOT / "LICENSES" / "MIT-donkeycar.txt"

    assert mit_license.exists()
    text = read_text(mit_license)
    assert "MIT License" in text
    assert "Copyright (c) 2017 Will Roscoe" in text


def test_notice_documents_donkeydrifter_fork_status():
    notice = PROJECT_ROOT / "NOTICE"

    assert notice.exists()
    text = read_text(notice)
    assert "DonkeyDrift" in text
    assert "Donkeycar" in text
    assert "MIT License" in text
    assert "Apache License 2.0" in text
    assert "not affiliated" in text.lower()


def test_third_party_notices_document_upstream_donkeycar():
    notices = PROJECT_ROOT / "THIRD_PARTY_NOTICES.md"

    assert notices.exists()
    text = read_text(notices)
    assert "Donkeycar" in text
    assert "https://github.com/autorope/donkeycar" in text
    assert "MIT License" in text


def test_setup_metadata_uses_donkeydrifter_identity():
    metadata = read_setup_metadata()

    # PyPI 包名保留 `donkeydrifter`，避免破坏已有 pip install / import。
    assert metadata["name"] == "donkeydrifter"
    assert metadata["author"] == "Haobot"
    assert metadata["author_email"] == "haobot2018@gmail.com"
    # url 为真实仓库地址（#441 死链修复 DonkeyDrifter→DonkeyDrift，本断言同步）
    assert metadata["url"] == "https://github.com/DonkeyDrift/DonkeyDrift"
    assert metadata["license"] == "Apache-2.0"
    # description / keywords 中保留品牌名 DonkeyDrift 与 PyPI 包名 donkeydrifter。
    assert "DonkeyDrift" in metadata["description"]
    assert "donkeydrifter" in metadata["keywords"]
    assert "License :: OSI Approved :: Apache Software License" in metadata[
        "classifiers"
    ]


def test_base_install_requires_simulator_and_pygame_dependencies():
    parser = ConfigParser()
    parser.read(PROJECT_ROOT / "setup.cfg", encoding="utf-8")

    install_requires = parser["options"]["install_requires"]
    assert "gymnasium" in install_requires
    assert "pygame" in install_requires


def test_readme_documents_donkeydrifter_identity_and_compatibility():
    readme = read_text(PROJECT_ROOT / "README.md")

    # 仓库 / 品牌名为 DonkeyDrift；PyPI 包名仍为 donkeydrifter。
    assert readme.startswith("# DonkeyDrift")
    assert "pip install donkeydrifter" in readme
    assert "import donkeydrifter as dk" in readme
    assert "import donkeycar as dk" in readme
    assert "CLI command remains `donkey`" in readme
    assert "not affiliated" in readme.lower()
    assert "LICENSES/MIT-donkeycar.txt" in readme


def test_docs_include_compatibility_and_attribution_guides():
    compatibility = PROJECT_ROOT / "docs" / "guide" / "donkeycar-compatibility.md"
    attribution = PROJECT_ROOT / "docs" / "guide" / "license-and-attribution.md"

    assert compatibility.exists()
    assert attribution.exists()

    compatibility_text = read_text(compatibility)
    assert "import donkeydrifter as dk" in compatibility_text
    assert "import donkeycar as dk" in compatibility_text
    assert "CLI command remains `donkey`" in compatibility_text

    attribution_text = read_text(attribution)
    assert "Apache License 2.0" in attribution_text
    assert "MIT License" in attribution_text
    assert "LICENSES/MIT-donkeycar.txt" in attribution_text
    assert "not affiliated" in attribution_text.lower()


def test_agent_docs_describe_donkeydrifter_migration_contract():
    for relative_path in ("AGENTS.md", "CLAUDE.md"):
        doc_path = PROJECT_ROOT / relative_path
        if not doc_path.exists():
            # AGENTS.md/CLAUDE.md 是本机私有 agent 指南，按防隐私泄露铁规不入库，
            # 干净 clone 中不存在，此时跳过（存在时仍校验迁移契约内容）。
            pytest.skip(f"{relative_path} 为本机私有文档、未入库，跳过契约校验")
        text = read_text(doc_path)
        # 品牌已迁移到 DonkeyDrift，但 PyPI 包名 / import 别名 donkeydrifter 仍保留。
        assert "DonkeyDrift" in text
        assert "donkeydrifter" in text
        assert "兼容" in text or "compatibility" in text.lower()
        assert "donkeycar" in text
        assert "CLI" in text
        assert "donkey" in text
        assert "Apache" in text
        assert "MIT" in text
def test_makefile_package_uses_modern_build_backend():
    makefile = read_text(PROJECT_ROOT / "Makefile")

    assert "python -m build --sdist --wheel" in makefile
    assert "python setup.py sdist" not in makefile


def test_python_ci_checks_donkeydrifter_import_and_build():
    workflow = read_text(
        PROJECT_ROOT / ".github" / "workflows" / "python-package-conda.yml"
    )

    assert "Python package and test DonkeyDrift" in workflow
    assert "Install DonkeyDrift" in workflow
    assert "import donkeydrifter; from donkeydrifter import Vehicle" in workflow
    assert "import donkeycar; from donkeycar import Vehicle" in workflow
    assert "python -m build --sdist --wheel" in workflow


def test_python_ci_installs_simulator_dependency_without_missing_version_script():
    workflow = read_text(
        PROJECT_ROOT / ".github" / "workflows" / "python-package-conda.yml"
    )

    assert "gym-donkeycar @ git+https://github.com/tawnkramer/gym-donkeycar@" in workflow
    assert "scripts/patches/gym-donkeycar-linux-resilience.patch" in workflow
    assert workflow.index("Install simulator test dependency") < workflow.index("Run tests")
    assert '"tensorflow==2.15.1"' in workflow
    assert "pip install -e .[pc,dev]" not in workflow
    assert 'CUDA_VISIBLE_DEVICES: "-1"' in workflow
    assert "/home/aidlux/projects" not in workflow
    assert "scripts/check_versions.py" not in workflow


def test_super_linter_workflow_uses_donkeydrifter_name():
    workflow = read_text(PROJECT_ROOT / ".github" / "workflows" / "superlinter.yml")

    assert "Lint DonkeyDrift" in workflow


def test_torch_extra_pins_fastai_below_incompatible_2_8_series():
    parser = ConfigParser()
    parser.read(PROJECT_ROOT / "setup.cfg", encoding="utf-8")

    torch_extra = parser["options.extras_require"]["torch"]
    assert "torch==2.1.*" in torch_extra
    assert "fastai<2.8" in torch_extra


def test_pypi_trusted_publishing_workflow_is_configured():
    workflow_path = PROJECT_ROOT / ".github" / "workflows" / "publish-pypi.yml"

    assert workflow_path.exists()
    workflow = read_text(workflow_path)
    assert "Publish DonkeyDrift to PyPI" in workflow
    assert "tags:" in workflow
    assert '"v*"' in workflow
    assert "id-token: write" in workflow
    assert "environment: pypi" in workflow
    assert "pypa/gh-action-pypi-publish@release/v1" in workflow
    assert "python -m build --sdist --wheel" in workflow
    assert "python -m twine check dist/*" in workflow


def test_pc_and_macos_extras_match_uv_training_course():
    parser = ConfigParser()
    parser.read(PROJECT_ROOT / "setup.cfg", encoding="utf-8")
    extras = parser["options.extras_require"]

    pc = {line.strip() for line in extras["pc"].splitlines() if line.strip()}
    macos = {line.strip() for line in extras["macos"].splitlines() if line.strip()}

    # pc extra 按平台拆分（Issue #375）：Linux 带 and-cuda 的 TF 2.19，
    # macOS 裸 TF 2.19，Windows 锁 2.10.1（TF ≥2.11 无 Windows 原生轮）
    assert 'tensorflow[and-cuda]>=2.19,<2.20 ; platform_system == "Linux"' in pc
    assert 'tensorflow>=2.19,<2.20 ; platform_system == "Darwin"' in pc
    assert 'tensorflow==2.10.1 ; platform_system == "Windows"' in pc
    assert 'numpy<2 ; platform_system == "Windows"' in pc
    assert 'tf-keras ; platform_system != "Windows"' in pc
    assert "tensorflow==2.15.*" not in pc
    assert "tensorflow==2.15.*" in macos
    assert "tensorflow-metal" in macos
    for requirements in (pc, macos):
        assert "kivy" not in requirements
        assert "kivy-garden.matplotlib" not in requirements



def test_aiortc_requirement_pins_upper_bound_compatible_with_lock():
    parser = ConfigParser()
    parser.read(PROJECT_ROOT / "setup.cfg", encoding="utf-8")

    lines = [ln.strip() for ln in parser["options"]["install_requires"].splitlines()]
    aiortc_specs = [ln for ln in lines if ln.startswith("aiortc")]
    assert len(aiortc_specs) == 1
    spec = aiortc_specs[0]
    assert "<1.17" in spec, f"aiortc 需锁上界 <1.17（1.18 破坏 Vp8Encoder 接口）: {spec}"

    lock_text = read_text(PROJECT_ROOT / "requirements-lock.txt")
    lock_versions = [ln.split("==")[1].split()[0].rstrip(";\\")
                     for ln in lock_text.splitlines()
                     if ln.strip().startswith("aiortc==")]
    assert lock_versions, "requirements-lock.txt 应锁定 aiortc 版本"
    for ver in lock_versions:
        nums = tuple(int(x) for x in ver.split(".")[:2])
        assert (1, 15) <= nums < (1, 17)
