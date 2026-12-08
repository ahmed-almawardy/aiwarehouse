from pathlib import Path

from tests.repo_files import read_or_skip

ROOT = Path(__file__).resolve().parents[2]


def test_staging_deploy_checks_out_the_exact_fetched_commit():
    workflow = read_or_skip(ROOT / ".github/workflows/deploy-staging.yml")
    assert "git fetch --no-tags origin '$DEPLOY_SHA'" in workflow
    assert "git checkout --detach FETCH_HEAD" in workflow
    assert "git checkout --detach '$DEPLOY_SHA'" not in workflow


def test_production_deploy_is_pinned_to_validated_sha_not_moving_branch():
    workflow = read_or_skip(ROOT / ".github/workflows/deploy-production.yml")
    assert "validated_sha: ${{ steps.pin.outputs.sha }}" in workflow
    assert 'sha=$(git rev-parse HEAD)' in workflow
    assert "DEPLOY_SHA: ${{ needs.validate.outputs.validated_sha }}" in workflow
    assert "git fetch --no-tags origin '$DEPLOY_SHA'" in workflow
    assert "git checkout --detach FETCH_HEAD" in workflow
    assert "git checkout --detach '$DEPLOY_REF'" not in workflow


def test_production_workflow_validates_commit_sha_before_ssh_deploy():
    workflow = read_or_skip(ROOT / ".github/workflows/deploy-production.yml")
    assert "[[ \"$DEPLOY_SHA\" =~ ^[0-9a-f]{40}$ ]]" in workflow


def test_staging_workflow_validates_manual_ref_before_remote_shell_interpolation():
    workflow = read_or_skip(ROOT / ".github/workflows/deploy-staging.yml")
    assert '[[ "$DEPLOY_SHA" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$ ]]' in workflow
    assert "git fetch --no-tags origin '$DEPLOY_SHA'" in workflow
