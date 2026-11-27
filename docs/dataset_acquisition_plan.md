# PromoLift X Dataset Acquisition Plan

## 1. Dataset and original source

- **Dataset:** Dunnhumby *The Complete Journey*
- **Original source:** Dunnhumby Source Files, which describes the dataset as a representation of household-level transactions over two years from 2,500 frequent-shopping households. It says the data includes purchases across the store and customer attributes and direct-marketing contact history for select households.
- **Official source page:** [Dunnhumby Source Files — The Complete Journey](https://www.dunnhumby.com/source-files/)

The official page confirms the dataset's general scope, but it does not enumerate the CSV filenames or document their schema. The eight CSV filenames listed below were verified in the acquired archive and their headers were inspected; the Dunnhumby user guide provides additional documentation for `causal_data.csv`. The acquired archive is the verified inventory for this copy, not a guarantee that every distributed copy has identical files. Do not infer column names, data types, row counts, or join keys from filenames.

## 2. Why it fits PromoLift X

The dataset is a useful candidate because its stated coverage combines household-level purchases across a store with customer attributes and direct-marketing contact history. That scope can support exploratory work on spending patterns, customer purchasing behaviour, and associations between marketing contact and subsequent shopping. Its transaction and marketing context also makes it relevant to investigating promotion-related questions, subject to confirming what the acquired files actually contain.

The official description identifies the dataset as a representation for research and classroom use, not as a guarantee of a complete, representative, or randomized experiment. Findings should be framed accordingly.

## 3–4. Verified CSV files and possible business questions

The filenames below are present in the acquired archive. The first seven rows identify likely file roles from their names and observed headers; verify detailed interpretation and relationships against the user guide before analysis. The eighth row, `causal_data.csv`, has a documented exposure-data role described below.

| CSV filename | Role and status | Example business questions it may help investigate |
|---|---|---|
| `transaction_data.csv` | Household purchase or transaction records | How does recorded spending vary over time? What purchasing patterns appear in the acquired observation period? |
| `product.csv` | Product reference information | Which product groupings can be compared? Do recorded product purchases differ across groups? |
| `hh_demographic.csv` | Household attribute information | Are purchasing or spending patterns associated with the household attributes documented in the file? |
| `campaign_desc.csv` | Campaign description or reference information | What campaign details are documented, and which campaign types can be distinguished? |
| `campaign_table.csv` | Household-to-campaign information | Which households are associated with campaigns, and how do their recorded purchases compare over time? |
| `coupon.csv` | Coupon reference or distribution information | Which coupon-related details are available, and what offers or products do they refer to? |
| `coupon_redempt.csv` | Coupon redemption records | Which recorded redemptions can be related to coupon or household information, if the documented identifiers permit it? |
| `causal_data.csv` | **Verified:** product-, store-, and week-level display and mailer exposure information. The observed CSV header is `PRODUCT_ID`, `STORE_ID`, `WEEK_NO`, `display`, `mailer`; the guide refers to the corresponding fields as `product_id`, `store_id`, `week_no`, `display`, and `mailer`. The guide documents codes for the display and mailer fields; consult its coding reference to interpret individual values. | Which product/store/week records are associated with display or mailer exposure? How do observed transaction outcomes compare across documented exposure-code groups, where the records can be aligned appropriately? |

The `display` and `mailer` fields represent documented promotional exposure information, with codes whose meanings should be decoded using the user guide rather than guessed. When the relevant time and product/store/week records can be aligned with transaction data, this table may support descriptive promotional exposure analysis—for example, comparing observed outcomes for records with different documented exposure codes.

The presence of exposure information does **not** establish that display or mailer exposure caused any observed sales or purchasing differences. Comparisons may reflect selection, timing, other promotions, or other confounding factors; causal claims require a suitable design and additional assumptions and checks.

For all files, the example questions are investigation ideas, not guarantees about supportable analysis. Verify relationships, time windows, coding, and limitations in the user guide before drawing conclusions.

## 5. Expected limitations and risks

- **Limited population:** The official description refers to 2,500 frequent-shopping households. Do not assume the sample represents all customers, retailers, or shopping patterns.
- **Limited time and retail context:** The official page describes a two-year period and one retailer context. Results may not generalize to other time periods, retailers, or markets.
- **Marketing coverage may be selective:** Customer attributes and direct-marketing contact history are stated to cover select households. Check which records are covered and whether that affects comparisons.
- **Causal claims need care:** Observed differences between contacted and non-contacted households do not, by themselves, show that a campaign caused a change. Selection, timing, and other confounding factors may explain differences.
- **Promotion coverage varies by file:** The user guide documents display and mailer exposure codes in `causal_data.csv`. Confirm their documented meanings and how the table relates to transaction records before analysis; do not treat exposure as evidence of causal impact.
- **Distribution differences:** Copies from third-party mirrors may be renamed, repackaged, incomplete, or altered. Prefer the original source and compare the acquired archive with the official description and documentation.
- **Data quality and compatibility:** Missing values, duplicate records, inconsistent identifiers, encoding, delimiters, and date formats must be checked after acquisition rather than assumed.
- **Privacy and permitted use:** Even when records use household identifiers, treat them as sensitive. Review the source's terms and any restrictions before downloading, sharing, or publishing derived results.
- **File size and tooling:** Dunnhumby warns that downloads may take several minutes and the data may contain millions of rows. Plan to inspect files with suitable tools rather than relying on spreadsheet row limits.

## 6. Post-download verification checklist

Do not begin analysis until the following checks have been completed and documented:

- [ ] Confirm the download came from the official Dunnhumby Source Files page, or record the reason and provenance if an alternative was necessary.
- [ ] Review the applicable terms of use, access conditions, and any redistribution restrictions.
- [ ] Preserve the downloaded archive unchanged; record its filename, source URL, download date, and a checksum if available.
- [ ] List the archive contents and compare them with the accompanying readme or data dictionary. Note missing, additional, or renamed files; do not assume the anticipated list is complete.
- [ ] Read the user guide's `causal_data.csv` section and use its display and mailer code documentation when interpreting those fields.
- [ ] Check that each expected file opens and is not empty or truncated. Record actual file sizes and row counts only after observing them.
- [ ] Inspect each CSV's header, delimiter, text encoding, quoting, and line endings. Document the observed structure; do not guess schema details from filenames.
- [ ] Check observed date ranges, missing values, duplicate records, and any unexpected formatting or invalid-looking values.
- [ ] Use the dataset's documentation to identify intended identifiers and relationships before attempting joins. Check join coverage and unexpected unmatched records.
- [ ] Reconcile basic record and value summaries across related files where the documentation makes such comparisons meaningful.
- [ ] Confirm raw files remain unchanged and stored only in the designated raw-data location.
- [ ] Record findings, anomalies, and decisions in project documentation before proceeding to data preparation.

## 7. Protecting raw data

Store original downloaded files under `data/raw/` and treat that directory as read-only source material. Do not edit, rename, or clean the original files in place; any future prepared outputs should be kept separate from raw inputs.

The project [`.gitignore`](../.gitignore) excludes `/data/raw/` from Git. Before every commit or push, check Git's status and confirm no dataset files are staged or tracked. A `.gitignore` rule does not remove a file that has already been committed and does not prevent someone from explicitly force-adding a file. If raw data is ever tracked by mistake, stop and remove it from version control history as appropriate before sharing the repository. Do not upload the dataset to a public repository or other service unless its terms explicitly permit that use.

## Source

- Dunnhumby, [Source Files — The Complete Journey](https://www.dunnhumby.com/source-files/) (official dataset description; accessed 2026-11-22).
- Dunnhumby, *The Complete Journey User Guide*, included in the acquired archive at `data/raw/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby - The Complete Journey User Guide.pdf` (documents the `causal_data.csv` display and mailer exposure codes).
