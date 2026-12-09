from pathlib import Path


ROOT = Path(__file__).parents[1]


def test_pm_sync_task_is_scheduled_for_0730():
    installer = (ROOT / "install_sync_task.ps1").read_text(encoding="utf-8")

    assert 'Join-Path $projectRoot "run_pm_sync_task.ps1"' in installer
    assert 'New-ScheduledTaskTrigger -Daily -At "07:30"' in installer
    assert 'TaskName "Correctivo HF - PM"' in installer


def test_sap_author_directory_task_runs_every_30_days():
    installer = (ROOT / "install_sync_task.ps1").read_text(encoding="utf-8")

    assert 'Join-Path $projectRoot "sync_sap_authors.py"' in installer
    assert 'New-ScheduledTaskTrigger -Daily -DaysInterval 30 -At "08:40"' in installer
    assert 'TaskName "Correctivo HF - Autores SAP"' in installer