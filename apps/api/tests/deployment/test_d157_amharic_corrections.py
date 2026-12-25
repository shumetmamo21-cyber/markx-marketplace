"""`deploy.sh amharic-corrections` (D-157): the list alone, from the release that runs. What
stands in it is tested in tests/api/test_d157_somebody_reads_all_the_amharic.py."""

from __future__ import annotations

from tests.deployment.test_d105_scripts import Server, server  # noqa: F401  (a fixture)


def test_the_list_comes_from_the_release_that_runs_and_can_be_kept_in_a_file(
    server: Server,  # noqa: F811
) -> None:
    done = server.deploy_sh("amharic-corrections")
    assert done.returncode == 0, done.stderr
    (run,) = [line for line in server.log if "markx.amharic" in line]
    # Without a terminal: nothing but the list goes to the output.
    assert run.endswith("run --rm -T --no-deps api python -m markx.amharic.taken")
    assert server.deploy_sh("amharic-corrections", "more").returncode != 0
    (server.config / "releases.log").write_text("")
    nothing = server.deploy_sh("amharic-corrections")
    assert (nothing.returncode != 0, "no release deployed yet" in nothing.stderr) == (True, True)
