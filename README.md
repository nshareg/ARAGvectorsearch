aragvectorsearch
a small desktop app i built for my capstone to test hnsw search with metadata filters. the engine is written in java and the ui uses python and tkinter.
build and run
you need python 3.12+ with tkinter and jdk 25. if you have multiple jdks, point JAVA_HOME to jdk 25.

from the project root, run ./run.sh on macos or linux, or run.bat on windows. on macos you can also double-click Launch.command.

the app compiles the java code automatically. to build without opening the app, run python3 scripts/build.py or py -3 scripts/build.py on windows.
try it
1. in datasets, click load example.
2. select the example dataset and click build / replace hnsw index with the default settings.
3. in search, choose dataset vector, enter doc-001, set top-k to 3 and click search.
you should get doc-001, doc-002 and doc-003, in that order. the first match is the query itself, so its squared l2 distance is zero.
your own data
import a jsonl, json, csv or fbin file. all vectors in a dataset need the same number of coordinates. see [catalog.jsonl](examples/catalog.jsonl) for a sample.

datasets stay in data/. the index lives in memory, so rebuild it after restarting the app.