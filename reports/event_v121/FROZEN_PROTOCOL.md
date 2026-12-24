# Event Alpha V12.1 — Frozen Extraction Validation Protocol

Frozen on 2026-12-24 before any V12.1 parser result was evaluated.

## Base

- Base branch: `research/event-alpha-v12-guidance-revisions`
- Base commit: `ca38db6646c7b507761822d5766c5cdbb8f247dd`
- Working branch: `research/event-alpha-v12-1-extraction-validation`
- Parser version: `12.1.0`
- Seed: `1212026`
- V12 source, reports, SEC cache, and `outputs/event_v12/REVIEW_REQUIRED.csv` are not modified.

## Pilot accession manifest

- Manifest: `outputs/event_v12/document_manifest.parquet`
- Manifest SHA-256: `afb745221bf6e3e39dd151b2b24401c5ec74f623b5ac6baa3babd2d24f47f88c`
- Documents: 120
- Verified EX-99.1 exhibits: 86
- Exhibit hash mismatches against the V12 manifest: 0
- Frozen inventory SHA-256: `ccc9d057dd74061a1fe71575a78ceb0d8dcd944e390af9266c82f5a9c74594ef`

## Issuer split

All documents from one issuer stay in one partition. Issuers are ordered by `stable_hash([1212026, cik])`. The first `round(n/3)` issuers are locked validation issuers.

| CIK | Partition |
|---|---|
| 0000021665 | development |
| 0000032604 | development |
| 0000050863 | development |
| 0000079879 | validation |
| 0000087347 | validation |
| 0000104169 | development |
| 0000354950 | development |
| 0000713676 | validation |
| 0000715957 | validation |
| 0000731766 | development |
| 0001053507 | development |
| 0001090012 | development |
| 0001091667 | development |
| 0001326801 | validation |
| 0001341439 | development |

Validation outcomes are not inspected while extraction rules are developed. Development parsing may be inspected. Validation parsing is scored only after rules are frozen by this protocol and the later implementation commit.

## Source document hashes

| Accession | CIK | Exhibit | SHA-256 | Partition |
|---|---|---|---|---|
| 0000032604-16-000091 | 0000032604 | exhibit_a2016q3release_ex991.htm | `a1b1b85ff3b3d141da5970fe58a8b186aee078e441155fd97d9d0d3ed7e6ac76` | development |
| 0000032604-16-000101 | 0000032604 | exhibit_a2016q4release_ex991.htm | `38885d45da5c8adefce7ed311b927ad9f15de2ba950b903d476a754d841c1809` | development |
| 0000032604-21-000025 | 0000032604 | exhibit_a2021q3release_ex991.htm | `b66708f95990b95f7f9d9b72774fd6236dc65d904b0c86fa06c06ad610c54aae` | development |
| 0000032604-26-000047 | 0000032604 | exhibit_apensionrestatementxex991.htm | `48f5e8673848f40b4efd30dc885565131ca56802d91e19ede422d9a18d074c9d` | development |
| 0000032604-26-000049 | 0000032604 | exhibit_a2026q4release_ex991.htm | `148a7be8274a8f1addc19a58c3faf5328a503c2d0c97beb33bc4d37abcaa05dc` | development |
| 0001193125-23-133091 | 0000032604 | exhibit_d476266dex991.htm | `9b63cf5f6a8794376e65af03256f8eceefe2a967061cc7613a209e2e5d529aff` | development |
| 0000050863-17-000047 | 0000050863 | exhibit_a2017q3-earningsrelease.htm | `7d24b3f1addf54c72b146f2d4a8bff76fe7a13447ea03eb101a45bffff1aaa9f` | development |
| 0000050863-18-000003 | 0000050863 | exhibit_q4-2017_earningsrelease.htm | `d6747df064ff7dfee67bc555a4d13da1fe2610c2c082339418b974a6fdc5d63e` | development |
| 0000050863-20-000007 | 0000050863 | exhibit_q4-2019earningsrelease.htm | `363846cda03c226f37e111d8cb39ae2acb55b8e613597d8d4bf1a996143fa496` | development |
| 0000050863-20-000016 | 0000050863 | exhibit_q1-2020earningsrelease.htm | `ac70902af636b762aef700c49a437501605c363a6634346ebc129107a4242058` | development |
| 0000050863-23-000005 | 0000050863 | exhibit_q422_earningsrelease.htm | `0dcddc56d45c02a086d2229f181a28f3d08a841b65ba0fefc41ee2308d8c9332` | development |
| 0000050863-23-000027 | 0000050863 | exhibit_q123_earningsrelease.htm | `9d0650eea65e4c4323921ca975328651dff19ce9ac86c1306f34e4e778f00f4e` | development |
| 0000050863-25-000107 | 0000050863 | exhibit_q225_earningsrelease.htm | `fa2be857525b7751b76570602624ab553cfde2b3223a369246c9a17eff999094` | development |
| 0000050863-25-000169 | 0000050863 | exhibit_q325earningsrelease.htm | `f365bad7bce8b606216295a8ed01271a2a0dd43e7c8e2492b7cc335fd242905f` | development |
| 0000104169-16-000074 | 0000104169 | exhibit_earningsrelease-1312016.htm | `96e86fb41d08e63a514c66fb4965bde4bf4435f30990c55727ef0af4a3f975f6` | development |
| 0000104169-16-000083 | 0000104169 | exhibit_earningsrelease-4302016.htm | `6925cb2804c5a9fae9613032aec9b91cf7240c669c9147c57e562cee1d7467a8` | development |
| 0000104169-21-000037 | 0000104169 | exhibit_earningsreleasefy22q1.htm | `129809f4b14c499db9df3589a30220bcbfa012a6b765984405736a2b715fb9d2` | development |
| 0000104169-21-000054 | 0000104169 | exhibit_earningsreleasefy22q2.htm | `6aca452d173f6802ae04ff22c52dfdc59bb4c83f942c46e8f6c579debda2494e` | development |
| 0000104169-22-000077 | 0000104169 | exhibit_earningsreleasefy23q3.htm | `a7757d10cb750b425ddd6759548aedf7b34f81e53fc29732126f90e465d17985` | development |
| 0000104169-23-000010 | 0000104169 | exhibit_earningsreleasefy23q4.htm | `e54aef9d3b8fd10255031c59153346ceed40691bbd9cbd5915fe290e63d09794` | development |
| 0000104169-26-000145 | 0000104169 | exhibit_earningsreleasefy27q2.htm | `65109ffb7a0901d0b46af0338e374a886b560eae167a2c1be704d05f1f47bbda` | development |
| 0000104169-26-000168 | 0000104169 | exhibit_earningsreleasefy27q3.htm | `6a9f62eed6759f05329cec067125eccb5ad222cdd4805a33ac40f9af2141e78d` | development |
| 0000354950-16-000056 | 0000354950 | exhibit_hd_exx991x01312016.htm | `1858466a4e352a64e6fa5c051f964c85ff1d74464d37c4f4e10b6815a3326e1b` | development |
| 0000354950-16-000063 | 0000354950 | exhibit_hd_exx991x05012016.htm | `f34687457b3889165ba96e3e792a45e4d9197e5acf8b70d30b0ebb4399ff20da` | development |
| 0000354950-19-000020 | 0000354950 | exhibit_hd_exhibit991x05212019.htm | `14ff94ed066cb52b7ecc4c1ce2b018379f7b8348a765330eeb6f58e7c5aacaad` | development |
| 0000354950-19-000054 | 0000354950 | exhibit_hdexhibit99108202019.htm | `cf5409239435325e23404df6c0774c72d749f0639a7b71adaa7f8fbcfffa59cf` | development |
| 0000354950-22-000025 | 0000354950 | exhibit_hd_ex991x01302022xactive.htm | `2ed72975ac55525bf5c0abcf06f530be6fe077dc05e16210208e26d2cf242af7` | development |
| 0000354950-22-000125 | 0000354950 | exhibit_hd_ex991x05012022xactive.htm | `d8db2a752588b9d078d143f14184b0f29b19227bfc50502a94b33727ebac83ba` | development |
| 0000354950-26-000101 | 0000354950 | exhibit_hd_exhibit991x05032026.htm | `bdb8488c704a457290a7315ded8cd8f385cfcae11b5ef6fe6e27af429cd951bd` | development |
| 0000354950-26-000145 | 0000354950 | exhibit_hd_exhibit991x08022026.htm | `4b3d644e3439d56f0f331de5fbbd346483686062fd044f7e1f86d761df97e75f` | development |
| 0000713676-17-000017 | 0000713676 | exhibit_baab20178k.htm | `46bcc4b6ba55e7033e1e2e3ac1289ee9ef0e1984624c682b7f740095a05b0c2f` | validation |
| 0000713676-18-000014 | 0000713676 | exhibit_a4q17financialhighlightsan.htm | `36a2dceb862f6142dcc1a3c650a7f0dd1ffa0e89820a1337ac0e61fe6e53e87a` | validation |
| 0000713676-20-000135 | 0000713676 | exhibit_q32020financialsupplement.htm | `0ec08db43e35a0d7a51dbf9e16777ffcb13ce54d34d7d092540c2611b227c7d8` | validation |
| 0000713676-21-000011 | 0000713676 | exhibit_q420inancialhighlightsandn.htm | `e37b0469172d607b9c1f4bd2b100d95cc9f3df7f042f765c056de4a356fe1efb` | validation |
| 0000713676-23-000005 | 0000713676 | exhibit_q42022financialhighlightsa.htm | `156b71e41e05690f1a7eeb06f1344168e9fc0cd3e29ead0be9f87f21e31fa927` | validation |
| 0000713676-23-000029 | 0000713676 | exhibit_q12023financialhighlightsa.htm | `eca804d0c0284f99de7b086c407962cbf02eef1aaa34b9b453dea688ea13773f` | validation |
| 0000713676-26-000006 | 0000713676 | exhibit_q42025financialhighlightsa.htm | `76b612432356c8d31d3e04b985bc2b62615068f6d48a5bee2c3fb3f872bb02f8` | validation |
| 0000713676-26-000026 | 0000713676 | exhibit_q12026financialhighlightsa.htm | `d9c9be084299ef0715d831bf1d11ab11001a2c72ce4bbedbad21c3386200f697` | validation |
| 0000731766-18-000002 | 0000731766 | exhibit_q42017exhibit991.htm | `30d7a2639fb7d5981764b0f43705d3c6e263dd0b6c4da4c5f0e21b552bc9d030` | development |
| 0000731766-18-000015 | 0000731766 | exhibit_a2018q1exhibit991.htm | `26a910cf55f4948f152085b3368ef151b91073f297a57f0532c9a207d7eabc5a` | development |
| 0000731766-19-000031 | 0000731766 | exhibit_a2019q3exhibit991.htm | `0a06ee59c56a6491d6f7af89d8b39b7d8b6e012a9994a5ba61111d9c8d748859` | development |
| 0000731766-20-000002 | 0000731766 | exhibit_a2019q4exhibit991.htm | `efa270ba94df1409db7e93e4917f5dfdad0d1b40e92b33392832b181bc39f5fb` | development |
| 0000731766-22-000016 | 0000731766 | exhibit_a2022q1exhibit991.htm | `836addd65ae39b7f3bbbe221277f548acc135f57698fc51dfec2e309ce45e45e` | development |
| 0000731766-22-000033 | 0000731766 | exhibit_a2022q2exhibit991.htm | `2e627e34ca904880908ef0d276a418a0a82bc1627c139227728ebf09d9608664` | development |
| 0000731766-25-000228 | 0000731766 | exhibit_a2025q2exhibit991.htm | `5658d722268d65dd29281a39b54f1e69d1180ebbe4b0fb1610a3bcc08daa614e` | development |
| 0000731766-25-000301 | 0000731766 | exhibit_a2025q3exhibit991.htm | `90c94666e18ced7a4f2bf38e9fb9a5ae354f86e167f31f507673efb48041c4fb` | development |
| 0001053507-17-000007 | 0001053507 | exhibit_pressreleaseq42016.htm | `2ac3581da3bf88f771409150b730db0c001aeb5fb89ea7535ea8b31a356872be` | development |
| 0001053507-17-000029 | 0001053507 | exhibit_pressreleaseq12017.htm | `599464f64921ee7ed3e8a367a6650455ed46f6f4eca39e54eaf69ed673fe7ac2` | development |
| 0001053507-19-000071 | 0001053507 | exhibit_pressreleaseq12019.htm | `5c1b991a854fec8b44e9427a7daa7b53ca797e7788eb403b886b691d62af0165` | development |
| 0001053507-19-000101 | 0001053507 | exhibit_pressreleaseq22019.htm | `54e75b12a882c89a1d093842d0fc132970f0b55becd729bf33f810d9708b97d9` | development |
| 0001053507-23-000021 | 0001053507 | exhibit_pressreleaseq42022.htm | `ef0d0d009a8d28bc5f42869b2e576cf887871d93c253ff705f617c95da81336e` | development |
| 0001053507-23-000112 | 0001053507 | exhibit_pressreleaseq12023.htm | `713483d1e3fd6cefe04d77a105db74536d364406016fbef3be0d643bed405e3d` | development |
| 0001053507-25-000100 | 0001053507 | exhibit_pressreleaseq12025.htm | `6449f374e7f07c7be50129168bb5f6fe39a36001c997540671f23688f0524413` | development |
| 0001053507-25-000117 | 0001053507 | exhibit_pressreleaseq22025.htm | `2246d914443a0ee01d9a7ac856ebaf587a97c7c5f01d83562fb4233a0107fa8d` | development |
| 0001193125-17-244271 | 0001090012 | exhibit_d401766dex991.htm | `20ab27a5377d349243996cd59ad0199d8e2d2d911daa4e8ab8dfe0ccf1c44819` | development |
| 0001193125-17-327164 | 0001090012 | exhibit_d485563dex991.htm | `169902f41ad5b278f62ccd46b7b383c445644dc0050b316b03a7fb532b345fbc` | development |
| 0001193125-20-209396 | 0001090012 | exhibit_d942475dex991.htm | `b3c7f57208727b6a15b1f0ce2e7ac1c0c40dda59e411c5eabec2269cf5caf9ab` | development |
| 0001193125-24-047938 | 0001090012 | exhibit_d746925dex991.htm | `e8392a42f52deca57653555c6836bbefad99030d9b0907b94cc76f4ccd0a1fbe` | development |
| 0001193125-24-127511 | 0001090012 | exhibit_d804489dex991.htm | `43a98fc6770eb8175e9417c7b398dbf0b318da7d80df2b59482980408414bb52` | development |
| 0001193125-26-332824 | 0001090012 | exhibit_d359332dex991.htm | `1652ab979b4b481f53713a7488edcb417ac2e718795499e68a52e3fa518e8280` | development |
| 0001193125-26-449884 | 0001090012 | exhibit_d120646dex991.htm | `ebbba41056e9dbbb8618f480fcb27f073b37620741a91ed477d0e98f87972c76` | development |
| 0001564590-20-021326 | 0001090012 | exhibit_dvn-ex991_7.htm | `3e33490cbcd0308d2ba6308253e246c5d240c91f4172e604748971f94863950d` | development |
| 0001091667-16-000469 | 0001091667 | exhibit_chtrexhibit991earningsrele.htm | `ec27daa368cb988442324deaa0c59e0102d630e4a9cbfa3048985275a511f0b4` | development |
| 0001091667-16-000548 | 0001091667 | exhibit_chtrexhibit991earningsrele.htm | `0b4ebe52e99a6284a84ca024b52dfa1fa3d4616c7856adb1be8e6f94a11327a4` | development |
| 0001091667-19-000111 | 0001091667 | exhibit_chtrexhibit991earnings.htm | `80dc99391f380d23b68efef22f4b604823255e53c9f257d7b8bc7e78a4300c92` | development |
| 0001091667-20-000023 | 0001091667 | exhibit_chtrexhibit991earnings.htm | `34a18dcf68ab68e7be94fc634bbad3c46554c0d449b8d1aa4f6b4503f9438ab1` | development |
| 0001091667-24-000103 | 0001091667 | exhibit_chtrex991earningsrelease63.htm | `c980c7e0d39e500c809ef3c9ac7e1d44d7c7c8f6bbc03cdc14da983d4e91dff0` | development |
| 0001091667-24-000121 | 0001091667 | exhibit_chtrex991earningsrelease93.htm | `e6974fcc1cd8dfd3d2bdbb5849311dfbe59836f47858386d9c8e7c81cf5abbdb` | development |
| 0001091667-25-000126 | 0001091667 | exhibit_chtrex991earningsrelease63.htm | `f907c111099210552322c7354c29d2f7e5f7474fba96e00d2102a9ce9b739c76` | development |
| 0001091667-25-000167 | 0001091667 | exhibit_chtrex991earningsrelease93.htm | `14d41d9514c05f4edaccbeac726ab0121c11d67506a503d3fd20f798a877feea` | development |
| 0001326801-16-000084 | 0001326801 | exhibit_fb-9302016xex991.htm | `2330515ed455cb4770801d1113ec9cb68b3f7add8996e79d4fc42a5c979594d8` | validation |
| 0001326801-17-000004 | 0001326801 | exhibit_fb-12312016xex991.htm | `58aac7bef06a795ce12a0c2439d2efd1657bcb7562a789b3ea57982cabcf059d` | validation |
| 0001326801-20-000010 | 0001326801 | exhibit_fb-12312019xexhibit991.htm | `918199db6f74a1d892cb053ab682a778fa9f95e4060116c76ca71d68f351dba3` | validation |
| 0001326801-20-000046 | 0001326801 | exhibit_fb-03312020xexhibit991.htm | `0775c9f0e65613a9b82eb93ef5cc86795a63d1a62d1bdad68c4b57eabc3d056b` | validation |
| 0001326801-23-000100 | 0001326801 | exhibit_meta09302023-exhibit991.htm | `0ae5799e50bdcaea6038d4f1ead7ed60a1b309eeceddb9896cd4d33d31934b3b` | validation |
| 0001326801-24-000010 | 0001326801 | exhibit_meta-12312023xexhibit991.htm | `e2817a805fb11eb30b9ddc9f9134da6893610e9c94a029381a45a781539dbbd4` | validation |
| 0001326801-25-000014 | 0001326801 | exhibit_meta-12312024xexhibit991.htm | `dee825a7008b32878ec27423b88c059aa9c69ac7714b72436e9a29151f11ff4d` | validation |
| 0001326801-25-000050 | 0001326801 | exhibit_meta-03312025xexhibit991.htm | `ebd675572408b4d09b26713ade246b2405ee4c38b2f96604f400965b799c8e15` | validation |
| 0000950170-24-104753 | 0001341439 | exhibit_orcl-ex99_1.htm | `54b6805a2a585df7487c29269bc165b146af89c27d6a27d312ba91e9fca22567` | development |
| 0000950170-24-134537 | 0001341439 | exhibit_orcl-ex99_1.htm | `95c8caac3736f2b2f3bdae1ce8ac5103c838fa3ffe3ab2b08fe638390a4580b8` | development |
| 0000950170-25-084831 | 0001341439 | exhibit_orcl-ex99_1.htm | `132820da45ea8859c6a945b605d2fc3c3dbda144984f915271fd0fd274592759` | development |
| 0001193125-16-710982 | 0001341439 | exhibit_d239177dex991.htm | `226fda611ddf881589d1ac7c25afba491d422549b5a131f9596b66f6272d4ae0` | development |
| 0001193125-16-794455 | 0001341439 | exhibit_d309371dex991.htm | `5824eb6330a06f120d9452c9ff2a82e658f5679327544f9ddccc300630edb56c` | development |
| 0001193125-25-199175 | 0001341439 | exhibit_orcl-ex99_1.htm | `87443cf2c8b1ef63fabc2a43941b7c2b5bdb7bb0fb30d086010520f8c5e5c24f` | development |
| 0001564590-21-012058 | 0001341439 | exhibit_orcl-ex991_6.htm | `ad1ba307fd92d00c16a0d7fd86fbee8603da509bfe2e1edf3bbf15cf0f9cb02f` | development |
| 0001564590-21-032994 | 0001341439 | exhibit_orcl-ex991_6.htm | `c5dc97caa8b71c199e719aec7928a5473b287d78d8af2f9395cc67d5e46c7a71` | development |

## Extraction schema

Each prediction records evidence_id, prediction_id, parser version, issuer, accession, acceptance timestamp, source locator, metric, accounting basis, period type, fiscal year, period end, currency, unit, reporting scope, per-share basis, metric definition, guidance role, low, high, midpoint, and confidence.

Canonical not-applicable values use `NOT_APPLICABLE`. Unresolved values remain unresolved and are not scored as correct.

## Matching rules

Comparable guidance keys are issuer_id, metric, period_end, period_type, currency, reporting_scope, accounting_basis, per_share_basis, and metric_definition.

History is processed in SEC acceptance order. Repeated disclosures in one accession are deduplicated. Previous guidance printed beside current guidance does not create a second event. A withdrawal invalidates the active forecast. An ambiguous intervening update blocks a stale comparison. Amendments are applied prospectively. Guidance from different fiscal years is never compared.

S13, S14, and S15 keep the V12 score definitions. EPS price-normalized scores are not calculated in V12.1.

## Validation thresholds

- Original V12 minimum: 60 independently reviewed records.
- New V12.1 safeguard: 60 reviewed accepted validation predictions, in addition to the original review-record floor.
- Precision at least 0.95.
- Complete-record accuracy at least 0.90, including numeric bounds, fiscal year, period end, currency, units, reporting scope, and guidance role.
- Missing reviewer identity, including NaN rendered as text, does not count.
- Uncertain labels remain unresolved.
- Unreviewed records are never counted as correct.
- Synthetic fixtures are functional tests only.

If fewer than 60 accepted validation predictions exist, the shortfall is reported and a later validation-only SEC sample may be proposed. That sample is not fetched in V12.1.

## Review sampling

The review queue includes every accepted validation prediction and a deterministic stratified diagnostic sample of rejected candidates. A separate document-level queue covers verified exhibits with no detections.

Oversampled ambiguity categories are diagnostic. They are not pooled into an unweighted population accuracy estimate.

Parser predictions stay hidden until an independent label is saved and locked. Existing V12 human labels are preserved and are imported only when provenance and independence can be verified. The current V12 review file contains no completed labels.

## Boundaries

V12.1 does not calculate returns, run event studies, simulate portfolios, or deploy a strategy. No additional SEC documents are downloaded.
