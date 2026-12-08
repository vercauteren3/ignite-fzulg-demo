# The rules fzulg-draft applies, and their sources

Written by `python -m fzulg_draft.rules.rules_doc` from `config/requirements_fzulg.toml` and `config/rules_2026.toml`. Do not edit by hand: change the rule files and run it again (a test checks).

Primary sources (checked 8 Dec 2026):

- **BSFZ form**: BSFZ, *Kurzübersicht zum Antragsformular* (13 pages, PDF of 5 Aug 2025). Pages are its *Seite n von 13*.
- **BSFZ guide**: BSFZ, *Leitfaden zur Antragstellung*, as of 10 Feb 2026.
- **FZulG**: Forschungszulagengesetz, gesetze-im-internet.de, as last amended 22 Dec 2025.
- **Ignite pages**: ignite-group.com/de-en/grants/forschungszulage/ and .../bsfz/ (principles only).

## Part 1. What the application needs (34 requirements)

Checked against every intake record by fixed rules (`requirements.py`), with no AI. Each one is saved in the record's `application` list with its status: fails, missing, confirm, covered, at_filing or not_applicable. Client rules are answered by record fields (read by Claude from the enquiry or typed by the analyst); filing rules are Ignite's own tasks when filing.

### Eligibility: rules the record can break

**1. Liable to tax in Germany** (`taxable`)

- Needed: Subject to income or corporation tax, with farming, business or self-employed income, and not tax-exempt.
- Source: FZulG, § 1(1)
- Who: the client. In the record: `company.taxable_in_germany`
- Applies: always. Stage: BSFZ certificate.
- Hard rule: fails when `company.taxable_in_germany` is no.

**2. R&D done for the company itself** (`own_rnd`)

- Needed: Work done on another company's behalf cannot be claimed; the client who commissioned it claims.
- Source: BSFZ guide, p. 4
- Who: the client. In the record: `project.project_type`
- Applies: always. Stage: BSFZ certificate.
- Hard rule: fails when `project.project_type` is contract_research_for_others.

**3. Project begun after 1 January 2020** (`start_after_2020`)

- Needed: Work started, or the contract placed, after 1 January 2020.
- Source: FZulG, § 8; BSFZ guide p. 3
- Who: the client. In the record: `project.project_start`
- Applies: always. Stage: BSFZ certificate.
- Hard rule: fails when `project.project_start` earlier than 2020-01.

### Company and portal access (BSFZ)

**4. ELSTER organisation certificate and portal account** (`elster`)

- Needed: The certificate logs the company in and pulls name, address, tax number, tax office and register data; an authorised person with name, email and phone; apply early.
- Source: BSFZ form overview, p. 4
- Who: the client. In the record: `company.elster_certificate`
- Applies: always. Stage: BSFZ certificate.

**5. Industry, legal form and legal representative** (`company_details`)

- Needed: Wirtschaftszweig, Rechtsform and gesetzlicher Vertreter (tax ID optional).
- Source: BSFZ form overview, p. 4
- Who: the client. In the record: `company.industry`, `company.legal_form`
- Applies: always. Stage: BSFZ certificate.

**6. Linked companies (§ 290 HGB)** (`linked_companies`)

- Needed: Each German one with name, address, legal form, tax office state and tax number, even if it does not apply; say whether any apply for the same year (they share the cap).
- Source: BSFZ form overview, pp. 5, 7; FZulG § 3(6), § 5(2)
- Who: the client. In the record: `company.linked_companies`
- Applies: always. Stage: BSFZ certificate.

**7. Figures for the last 3 closed financial years** (`company_figures`)

- Needed: Single company or group; provisional or not; start and end; staff and R&D staff (FTE); revenue; internal R&D (personnel, material and investment); R&D contracts inside and outside the EU/EEA; other public R&D funding last year (federal, state, EU) and its total.
- Source: BSFZ form overview, pp. 5-6
- Who: the client. In the record: `company.figures_3_years`
- Applies: always. Stage: BSFZ certificate.

**8. General confirmations (Belehrungen)** (`confirmations`)

- Needed: Entitlement, start after 2020, not an undertaking in difficulty, no unpaid EU aid recovery, contract-research conditions, record keeping.
- Source: BSFZ form overview, p. 7; FZulG § 9(2)-(4)
- Who: Ignite, when filing. In the record: nothing to collect
- Applies: always. Stage: BSFZ certificate.

### The project (BSFZ)

**9. Project title** (`title`)

- Needed: At most 200 characters, meaningful, no internal abbreviations.
- Source: BSFZ form overview, p. 7; BSFZ guide p. 2
- Who: the client. In the record: `project.project_title`
- Applies: always. Stage: BSFZ certificate.

**10. Project period** (`period`)

- Needed: The whole planned period, start and end as MM.JJJJ; a certificate covers past years, the current year and at most 3 full years ahead.
- Source: BSFZ form overview, p. 7; BSFZ guide p. 3
- Who: the client. In the record: `project.project_start`, `project.project_end`
- Applies: always. Stage: BSFZ certificate.

**11. Earlier BSFZ decision on this project** (`resubmission`)

- Needed: If it replaces one: the old project ID and the reasons, with the changes marked.
- Source: BSFZ form overview, p. 7; BSFZ guide pp. 2-3
- Who: the client. In the record: `project.earlier_bsfz_decision`
- Applies: always. Stage: BSFZ certificate.

**12. Research field (Forschungszweig) and subcategory** (`research_field`)

- Needed: By the project's technical focus, not the company's industry.
- Source: BSFZ form overview, p. 7; BSFZ guide p. 3
- Who: the client. In the record: `project.technical_field`
- Applies: always. Stage: BSFZ certificate.

**13. Form of work** (`form_of_work`)

- Needed: In-house, commissioned (partly or fully) and/or cooperation; at least one yes.
- Source: BSFZ form overview, p. 7
- Who: the client. In the record: `project.project_type`, `funding_scan.collaboration`
- Applies: always. Stage: BSFZ certificate.

**14. Goal and problem (question a)** (`goal`)

- Needed: At most 1,500 characters; one clearly defined project; concrete technical terms; no company goals or economic interest.
- Source: BSFZ form overview, p. 9; BSFZ guide pp. 1, 7
- Who: the client. In the record: `project.problem`
- Applies: always. Stage: BSFZ certificate.

**15. What is new against the state of the art (question b)** (`novelty`)

- Needed: At most 500 characters; how the result differs from what is established in the industry.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 8
- Who: the client. In the record: `project.novelty`
- Applies: always. Stage: BSFZ certificate.

**16. The work to be done (question c)** (`work`)

- Needed: At most 1,000 characters; methods and the route to a solution, tied to the goal; a list of general work packages is not enough.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 8
- Who: the client. In the record: `project.approach`
- Applies: always. Stage: BSFZ certificate.

**17. Uncertainties and where the approach could fail (question e)** (`uncertainty`)

- Needed: At most 1,000 characters; concrete technical reasons; not 'the goal may not be reached' and not economic risk.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 9
- Who: the client. In the record: `project.uncertainty`
- Applies: always. Stage: BSFZ certificate.

**18. Measurable success criteria** (`criteria`)

- Needed: The targets the results are compared with, e.g. accuracy, speed, cost or energy use.
- Source: FZulG, § 2(3)
- Who: the client. In the record: `project.success_criteria`
- Applies: always. Stage: BSFZ certificate.

**19. Where routine work ends** (`not_routine`)

- Needed: What existing knowledge and routine development cannot settle.
- Source: Ignite BSFZ page, 'How the procedure works in practice'; FZulG § 2(2)
- Who: the client. In the record: `project.beyond_routine`
- Applies: always. Stage: BSFZ certificate.

**20. Work plan (mandatory)** (`work_plan`)

- Needed: Per work package: short title, start and end MM.JJJJ within the project period, who does it (every contractor at least once), person-months.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 15
- Who: the client. In the record: `project.work_plan`
- Applies: always. Stage: BSFZ certificate.

**21. Exploitation horizon and keywords** (`horizon_keywords`)

- Needed: Scientific only, 1-5 years or under 1 year; at least 3 keywords in the industry's terms.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 10
- Who: the client. In the record: `project.horizon_keywords`
- Applies: always. Stage: BSFZ certificate.

**22. All texts in German** (`german`)

- Needed: Descriptions, work plans and attachments in other languages are not considered; at most 4,000 characters in total (plus 500 per contractor); optional: up to 2 PDF drawings, no extra text.
- Source: BSFZ guide, pp. 1, 7, 9
- Who: Ignite, when filing. In the record: nothing to collect
- Applies: always. Stage: BSFZ certificate.

### Contractors, partners, equipment (BSFZ)

**23. What the contractor does (question d)** (`contractor_work`)

- Needed: At most 500 characters per contractor; mainly R&D; not production to spec, routine measurement, routine services or buying goods.
- Source: BSFZ form overview, p. 9; BSFZ guide p. 8
- Who: the client. In the record: `costs.contractor`
- Applies: contractor costs are claimed. Stage: BSFZ certificate.

**24. Contractor details** (`contractor_details`)

- Needed: Type (company, linked company, research institute, university, unknown), name, country (if German: state, tax number), legal form, address, contract costs per year; management in the EU/EEA.
- Source: BSFZ form overview, p. 8; FZulG § 2(5)
- Who: the client. In the record: `costs.contractor`, `costs.contractor_details`
- Applies: contractor costs are claimed. Stage: BSFZ certificate.

**25. Cooperation partners and the overall goal** (`cooperation`)

- Needed: Per partner: type, name, country, legal form, address; the cooperation's overall goal (500 characters); questions a-e then cover only the company's own part.
- Source: BSFZ form overview, pp. 8, 10
- Who: the client. In the record: `project.partners`
- Applies: the project is done with partners. Stage: BSFZ certificate.

**26. Equipment used only in-house for this project** (`equipment_only`)

- Needed: Confirmation per item; bought or made after 27 March 2024; movable, depreciable, over EUR 800 each; not rented, not software.
- Source: BSFZ form overview, p. 11; BSFZ guide p. 16; FZulG § 3(3a)
- Who: the client. In the record: `costs.equipment_project_only`
- Applies: equipment depreciation is claimed. Stage: BSFZ certificate.
- Hard rule: fails when `project.project_start` earlier than 2024-03.

**27. Equipment details** (`equipment_details`)

- Needed: Per item: name, maker, model (100 characters each), quantity, purchase year, cost each, why it is needed (500 characters), the work packages that use it.
- Source: BSFZ form overview, p. 11; BSFZ guide pp. 17-18
- Who: the client. In the record: `costs.equipment`, `costs.equipment_details`
- Applies: equipment depreciation is claimed. Stage: BSFZ certificate.

### Money (BSFZ)

**28. Costs and person-months per calendar year** (`financial_frame`)

- Needed: Personnel costs; person-months (scientific, technical, other staff), matching the work plan; material and other R&D costs; contract costs inside and outside the EU/EEA; planned figures are allowed.
- Source: BSFZ form overview, p. 12; BSFZ guide pp. 20-22
- Who: the client. In the record: `team.team_size`, `team.time_share_pct`, `costs.personnel_costs_eur`, `costs.cost_year`
- Applies: always. Stage: BSFZ certificate.

**29. Other public funding for this project** (`other_funding`)

- Needed: Yes or no; if yes, the personnel and contract costs it covers; those costs are left out of the claim.
- Source: BSFZ form overview, p. 12; FZulG § 7
- Who: the client. In the record: `costs.other_public_funding`
- Applies: always. Stage: BSFZ certificate.

**30. Ignite declared as paid advisor** (`advisor`)

- Needed: Names of the advisers, and the firm's name, legal form and address; required even if paid only on success.
- Source: BSFZ form overview, p. 12
- Who: Ignite, when filing. In the record: nothing to collect
- Applies: always. Stage: BSFZ certificate.

**31. Closing declarations** (`closing`)

- Needed: Whether the company objects to external reviewers (§ 4(3) FZulBV); confirmation of the De-minimis regulation (EC) 1407/2013.
- Source: BSFZ form overview, p. 13
- Who: Ignite, when filing. In the record: nothing to collect
- Applies: always. Stage: BSFZ certificate.

### The claim at the tax office (Finanzamt), after the certificate

**32. Claim at the tax office** (`fa_application`)

- Needed: After the financial year ends, as an ELSTER data set; projects and actual costs precise enough to verify; confirm the certified facts have not changed.
- Source: FZulG, § 5(1)-(3); BSFZ guide p. 20
- Who: Ignite, when filing. In the record: nothing to collect
- Applies: always. Stage: Tax office claim, after the year ends.

**33. SME increase applied for** (`fa_sme`)

- Needed: The extra 10 points must be requested; SME per EU definition (staff, revenue or balance sheet, linked and partner companies).
- Source: FZulG, § 4(1)
- Who: the client. In the record: `company.employees`, `company.annual_revenue_eur`, `company.linked_companies`
- Applies: the company is an SME. Stage: Tax office claim, after the year ends.

**34. Time records and payroll** (`fa_records`)

- Needed: R&D hours per person, kept from the start; wages subject to wage tax plus the employer's statutory social contributions (§ 3 Nr. 62 EStG).
- Source: FZulG, § 3(1); Ignite FZulG page
- Who: the client. In the record: `team.time_records`
- Applies: always. Stage: Tax office claim, after the year ends.
- Hard rule: fails when `team.time_records` is no.

## Part 2. The cost estimate

Source: Ignite FDE challenge brief, Track B ("Rules for the cost estimate"), used for every claim year as the brief asks. Differences from the law are not calculated; they appear as notes (below).

| Rule | Value |
|---|---|
| Contract research counts at | 70% of the fees |
| Eligible costs capped at | EUR 12,000,000 per year |
| Rate | 25%; SME 35% |
| SME test | fewer than 250 employees and revenue up to EUR 50,000,000 |
| Personnel cost per FTE, plausible range | EUR 30,000 to EUR 200,000 (a judgement call, not law) |

### Notes the consultant gets when they apply

The code decides when each note applies (`checklist.py`); the legal references are in the text.

- **indicative**: This is an indicative estimate under the brief's simplified 2026 rules. The BSFZ certifies whether the project is R&D; the tax office then sets the amount.
- **sme_full_test**: SME status here uses headcount and revenue only. Check the balance sheet total and any linked or partner companies (the full SME test).
- **time_share**: Confirm that time records support about {pct}% of working time on the project for {team} people ({fte} full-time equivalents).
- **overhead**: Overheads are not included: the brief leaves them out. This project started in {start}, so the law adds a flat 20% for overheads; the real credit is higher.
- **overhead_none**: No 20% overhead: the project started in {start}, and the flat 20% applies only to projects begun after 31 December 2025.
- **planned_costs**: The {years} costs are planned figures. The credit is claimed on actual costs after the year ends; update them then.
- **same_figures**: The same annual figures are used for every claim year ({years}). Ask for each year's actual costs.
- **contract_research**: Contract research counts at 70%. Confirm the contract: research done on the client's behalf, and who the contractor is ({contractor}). Projects started before 28 March 2024 used 60%.
- **equipment_unknown**: Depreciation is counted on the assumption that the equipment ({equipment}) is used only for this project. If it is not, the credit is {amount} per year. Confirm with the client.
- **equipment_excluded**: Depreciation is excluded because the equipment is not used only for this project.
- **retro_years**: Claim years before 2026 ({years}) used other caps and rates, e.g. a EUR 10m cap from 28 March 2024 and EUR 4m from 1 July 2020. As the brief asks, this estimate applies the 2026 rules to every year. Recompute with each year's rules before filing.
- **reconstructed**: For past years, check that the open technical questions and discarded approaches were documented at the time. BSFZ applications often fail when the project is reconstructed after the fact.
- **per_fte**: Personnel cost per full-time equivalent is {amount}, outside the usual {low} to {high} range. Check what the personnel figure includes.
- **cap**: Eligible costs are above the EUR 12m annual cap, so the estimate uses EUR 12m for each year.
- **taxable_unknown**: Confirm that the company is liable to tax in Germany. Only then is it entitled to the Forschungszulage.
- **not_taxable**: As entered, the company is not liable to tax in Germany, so the Forschungszulage does not apply.
