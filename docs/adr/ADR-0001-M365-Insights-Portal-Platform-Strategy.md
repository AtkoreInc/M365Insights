Assuming you're already in the root of your Git repository:

Create an ADR folder

PowerShell

mkdir docs
mkdir docs\adr


or

New-Item -ItemType Directory -Force -Path docs\adr

Create ADR-0001
New-Item -ItemType File `
    -Path docs\adr\ADR-0001-M365-Insights-Portal-Platform-Strategy.md


Or simply:

ni docs\adr\ADR-0001-M365-Insights-Portal-Platform-Strategy.md -ItemType File

Open it in VS Code
code docs\adr\ADR-0001-M365-Insights-Portal-Platform-Strategy.md

Recommended ADR Structure

I would create the following now, even if they start out empty:

docs/
└── adr/
    ├── ADR-0001-M365-Insights-Portal-Platform-Strategy.md
    ├── ADR-0002-Technology-Stack.md
    ├── ADR-0003-Graph-Data-Collection.md
    ├── ADR-0004-Authentication-Strategy.md
    ├── ADR-0005-Data-Storage-Strategy.md
    └── ADR-0006-Reporting-Scheduling-Framework.md


Create them with:

ni docs\adr\ADR-0001-M365-Insights-Portal-Platform-Strategy.md -ItemType File
ni docs\adr\ADR-0002-Technology-Stack.md -ItemType File
ni docs\adr\ADR-0003-Graph-Data-Collection.md -ItemType File
ni docs\adr\ADR-0004-Authentication-Strategy.md -ItemType File
ni docs\adr\ADR-0005-Data-Storage-Strategy.md -ItemType File
ni docs\adr\ADR-0006-Reporting-Scheduling-Framework.md -ItemType File

Commit the ADR Foundation
git add docs/adr
git commit -m "docs: add ADR framework for M365 Insights Portal"
git push
