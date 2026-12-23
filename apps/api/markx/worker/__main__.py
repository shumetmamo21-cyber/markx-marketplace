import sys

if sys.argv[1:] == ["--check-heartbeat"]:
    # Asked every 30 seconds beside the running worker: answered before the
    # application is loaded (D-128).
    from markx.worker.heartbeat import check

    sys.exit(check())

from markx.worker.runner import main

sys.exit(main())
