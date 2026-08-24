ADR-0001
M365 Insights Portal Platform Strategy

Status: Proposed

Date: August 2026

Owner: Infrastructure Operations

Contributors: Tom Garner, Vikash Pandey

Context

Atkore requires a repeatable method for collecting, analyzing, and distributing Microsoft 365 operational and adoption reporting.

Current reporting is primarily accessed through the Microsoft 365 Admin Center and requires manual extraction and analysis.

Leadership has requested automated reporting for Microsoft 365 Copilot adoption and utilization, including:

Copilot User Activity
Copilot Chat Activity
Agent Usage

Future reporting requirements are expected across additional Microsoft 365 workloads.

Examples include:

Teams
SharePoint
OneDrive
Exchange Online
License Utilization
Security & Compliance
Secure Score

Developing individual solutions for each reporting request would create duplicated effort, inconsistent user experiences, and increased maintenance costs.

Decision

Atkore will create a centralized platform called:

M365 Insights Portal

The portal will provide:

Automated Microsoft Graph data collection
Historical data retention
Interactive dashboards
Scheduled report distribution
CSV, Excel, and PDF export capabilities
Executive-level KPI reporting

The platform will be designed as a modular framework.

Each report domain will be implemented as a module rather than as a separate application.

Examples:

Plain Text
1
M365 Insights Portal
2
 
3
├── Copilot
4
├── Agents
5
├── Teams
6
├── SharePoint
7
├── OneDrive
8
├── Licensing
9
└── Security
Show more lines
Architectural Principles
Graph First

Microsoft Graph will be the preferred source of data whenever available.

Benefits:

Supported Microsoft APIs
Consistent security model
Automation capable
Extensible
Build Once, Reuse Often

Common services shall be shared:

Authentication
Scheduling
Reporting engine
Export engine
Data storage

No report module shall implement duplicate functionality already available in the platform.

Historical Trending

The platform shall store historical snapshots.

This enables:

Adoption trends
Usage trends
ROI measurement
Executive reporting

The portal is not intended to be a real-time monitoring solution.

Incremental Delivery

Modules shall be delivered independently.

Initial delivery:

Plain Text
1
Copilot Adoption
2
Copilot Chat
3
Agent Usage
Show more lines

Future modules will be prioritized through the normal IT governance process.

Technology Direction

The preferred implementation stack is:

Plain Text
1
Python
2
Flask
3
Microsoft Graph
4
MSAL Authentication
5
Bootstrap
6
Chart.js
Show more lines

Data storage may evolve over time.

Initial implementations may use lightweight storage for rapid delivery while preserving a migration path to enterprise databases.

Detailed storage decisions will be documented separately.

Consequences
Positive
Single reporting platform
Consistent user experience
Reduced development effort
Reusable architecture
Easier maintenance
Future workload expansion
Negative
Initial platform investment required
Governance required for module growth
Long-term ownership responsibility for Infrastructure Operations
Success Criteria

The platform shall be considered successful when:

Copilot reporting is fully automated
No manual CSV exports are required
Executives receive scheduled reports
Historical reporting is available
New Microsoft 365 report domains can be added without redesigning the platform