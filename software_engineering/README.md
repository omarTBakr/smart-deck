# Software engineering docs

Run `./render.sh` after changing a `.puml` file. It needs `java` and graphviz `dot`; PlantUML is downloaded into `.tools/` and checked against its SHA-256. Set `PLANTUML_JAR` to use your own copy.

| Folder | Diagrams |
|---|---|
| `1_user_stories` | `deck`, `customize`, `phone_app` |
| `2_use_case_diagrams` | `overview`, `phone`, `laptop`, `phones` |
| `3_sequence_diagrams` | `press`, `connect`, `pair`, `edit`, `whole_system` |
| `4_class_diagrams` | `server`, `phones`, `layout`, `system`, `web`, `android`, `whole_system` |
