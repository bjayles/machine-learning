"""One module per pipeline stage: what it reads, which settings it uses, what it writes.

Each stage in dvc.yaml depends on its own module here (plus `common.py` and the
modules holding its logic), not on `cli.py`: the command-line routing can't change
a stage's results, so editing it doesn't make DVC rerun the pipeline.
"""
