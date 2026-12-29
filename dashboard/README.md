# Power BI page: build guide

One page that shows how the lending rule did on 283,026 loans from 2015 that it had never seen.

**No .pbix file is included.** You build the page by hand in Power BI Desktop with the files in this folder. It takes 7 visuals and 2 text boxes. When it is done, save screenshots in this folder (`dashboard/`), for example `dashboard/page.png`.

This guide was written without opening Power BI. The CSV files are tested against the results. The clicks, the measures and the theme are not tested in Power BI itself, and button names can differ a little between versions.

| File | What it is |
|---|---|
| `data/*.csv` | Four small summary tables. No row describes one loan. |
| `measures.dax` | All the formulas |
| `theme.json` | Colours and fonts |
| `export.py` | Rebuilds the CSV files: `python -m dashboard.export` (needs the project database) |

## What the numbers mean

- **Default rate:** out of 100 loans, how many were not repaid. 2015: 14.9.
- **Profit per $100:** what a lender would have kept for every $100 lent, over the whole 3-year loan. It is not a yearly rate. It is simulated: it asks what each rule would have earned on loans LendingClub really made. It ignores the lender's own costs of borrowing money and running the business.
- **Return:** the same idea as a percentage. A return of 6.4% is $6.40 per $100.
- **70% approved:** each rule picks the 70% of loans it likes best. This level was fixed before 2015 was opened, so it is the fair comparison.
- **App cutoff (86%):** the cutoff the demo app uses. It was chosen on XGBoost's own 2014 results, so it favours XGBoost. In 2015, 86% of loans were above it.
- **The four rules:** XGBoost (the model in use), logistic regression (a simpler model), LendingClub's own grade from A to G, and picking at random.
- **95% range:** where the true lead plausibly lies, given chance. If the range includes $0, there is no clear winner. The ranges treat loans as independent, so they are probably a bit too narrow.
- **Approve, review, reject:** what the app would do. Review means a person decides. The profit figures assume a reviewed loan is funded when it is above the cutoff.

Two numbers look alike but answer different questions. XGBoost's picks earned **$7.11** per $100. *All* 2015 loans together earned **$6.35** (6.4%), which is also what random picking earns.

## 1. Set up a blank report

1. Open Power BI Desktop and start a **Blank report**. Save it as `credit-risk.pbix`.
2. Go to **File > Options and settings > Options**. Under **Current file**:
   - **Data Load**: untick **Auto date/time**. This keeps months as plain dates.
   - **Data Load**: untick **Autodetect new relationships after data is loaded**.
   - **Regional Settings**: choose **English (United States)**, so that `0.5` is read as a half.
3. Press **OK**.

## 2. Load the four CSV files

For each file in `dashboard/data/`: **Home > Get data > Text/CSV**, pick the file, press **Transform Data**. Check the types (click the icon beside a column name to change one), then press **Close & Apply**.

| Table | Date | Text | Whole number | Decimal number |
|---|---|---|---|---|
| `loans_by_month` | `month` | `period` | `loans`, `defaults`, `approve`, `review`, `reject` | `funded_usd`, `actual_profit_usd` |
| `returns_by_quarter` | | `quarter`, `period` | `loans` | `funded_usd`, `predicted_profit_usd`, `actual_profit_usd` |
| `profit_by_rule` | | `comparison`, `rule` | | `loans`, `funded_usd`, `actual_profit_usd`, `lead_per_100_low`, `lead_per_100_high` |
| `segments_2015` | | `group_by`, `segment` | `loans`, `defaults` | `funded_usd`, `actual_profit_usd` |

- Keep the table names exactly as above. The formulas use them.
- Blanks are expected in two places. The 2012-13 months have no decisions, because the model learned from those loans and a decision on them would prove nothing. XGBoost has no lead over itself.

## 3. Relationships: none

Open **Model view** (left edge). The four tables should have no lines between them. If there is a line, right-click it and choose **Delete**. Each table is a separate summary of the same loans, so joining them would only confuse the totals. It also means that clicking one chart does not filter the others. That is on purpose.

## 4. Add the measures

A measure is a formula that Power BI works out for whatever a chart shows. These add up dollars or loans first and divide last. Averaging ready-made percentages would give wrong totals.

1. Open **DAX query view** (left edge). Delete any text there, paste all of `measures.dax`, and press **Run**.
2. Compare the results with the expected numbers in the comments at the bottom of the file. The **Result** dropdown switches between the two checks. If they differ, look at the data types in step 2 first.
3. Press **Update model with changes**. The measures appear under their tables in the Data pane.
4. Set the number formats. In **Report view**, click a measure, then use **Measure tools > Format**:

| Measures | Format |
|---|---|
| `Default rate`, `Approve share`, `Review share`, `Reject share`, `Predicted return`, `Actual return`, `Predicted return 2015`, `Actual return 2015`, `Segment default rate` | Percentage, 1 decimal |
| `Profit per $100`, `XGBoost lead per $100`, `Lead low`, `Lead high`, `XGBoost profit per $100`, `Lead over grade`, `Lead over logistic regression`, `Segment profit per $100` | Type `$0.00;-$0.00` in the Format box |
| `Loans with a decision` | Whole number |

`Lead 95% range` is text and needs no format.

## 5. Apply the theme and page size

1. **View > Themes > Browse for themes**, pick `theme.json`.
2. Click an empty part of the page. In **Visualizations > Format page > Canvas settings**, set **Type** to **Custom**, **Width** 1280, **Height** 900.

The colours carry meaning and are safe for colour-blind readers: **blue is XGBoost**, **black and grey are what really happened**.

## 6. Build the page

For every visual: click an empty part of the page, click the visual's icon, drag in the fields, then open **Format visual > General**:

- **Properties** holds Position (X, Y) and Size (width, height).
- **Title** holds the title. Its **Subtitle** goes in the same place.
- **Alt text** is read out by screen readers. Paste the title there.

| | Visual | X | Y | Width | Height |
|---|---|---|---|---|---|
| A | Text box: heading | 20 | 12 | 1240 | 60 |
| B | Card: five numbers | 20 | 80 | 1240 | 92 |
| C | Line chart: predicted against actual return | 20 | 188 | 450 | 300 |
| D | Clustered bar chart: XGBoost's lead | 486 | 188 | 328 | 300 |
| E | Table: both approval levels | 830 | 188 | 430 | 300 |
| F | Line chart: default rate by month | 20 | 504 | 402 | 300 |
| G | Stacked column chart: decisions by month | 438 | 504 | 404 | 300 |
| H | Clustered bar chart: riskiest groups | 858 | 504 | 402 | 300 |
| I | Text box: small print | 20 | 816 | 1240 | 72 |

### A. Heading

**Insert > Text box**. First line, 18 point bold: `Can a model pick better loans? Tested once on 283,026 loans from 2015`. Second line, 10 point: `36-month LendingClub loans. The model learned from 2012-2013, the rule was set on 2014, and 2015 was opened once at the end.`

### B. Five numbers

- **Visual:** Card. If your version has two, use the newer one, which takes several values.
- **Values, in this order:** `XGBoost profit per $100`, `Lead over grade`, `Lead over logistic regression`, `Predicted return 2015`, `Actual return 2015`.
- **Rename** each (double-click it in the Values box): `Profit per $100, XGBoost at 70% approved`, `Lead over grade, per $100`, `Lead over logistic regression, per $100`, `Return the model expected, 2015`, `Return the loans really made, 2015`.
- **Title:** off.
- **You should see:** $7.11, $0.17, $0.06, 10.4%, 6.4%.

### C. Predicted against actual return: the most honest chart here

- **X-axis:** `returns_by_quarter[quarter]`. **Y-axis:** `Predicted return`, then `Actual return`.
- **Order:** the **...** menu on the chart, **Sort axis > quarter**, then **Sort ascending**.
- **Lines:** `Predicted return` blue `#257DE0` and dashed, `Actual return` black `#191919` and solid. Turn **Markers** on.
- **Y-axis:** minimum 0, and turn its title off.
- **Title:** `2015 loans returned 6.4%, not the 10.4% the model expected`
- **Subtitle:** `Profit as a share of dollars lent, all loans, by quarter of issue. 2014 loans helped set the rule.`
- **Takeaway:** the model kept expecting about 10.4% while real returns slid from 10.3% to 5.8%. Use its expected profit to compare loans, never to forecast money.

### D. XGBoost's lead per $100

- **Y-axis:** `profit_by_rule[rule]`. **X-axis:** `XGBoost lead per $100`.
- **Filters pane:** drag in `comparison` and tick only **70% approved**. Without this the chart is empty, because the measure refuses to add the two levels together.
- **Error bars:** the **Analytics** icon (magnifying glass) in the Visualizations pane, **Error bars > Enabled: On**. Choose **By field**, **Upper bound** `Lead high`, **Lower bound** `Lead low`, **Relationship to measure** **Absolute**. Bar colour black.
- **Bars:** blue `#257DE0`. **Data labels:** on. Turn both axis titles off.
- **Title:** `XGBoost beats grade and random, and barely beats logistic regression`
- **Subtitle:** `Extra profit per $100 lent when each rule picks 70% of 2015 loans. Black lines: 95% range.`
- **Takeaway:** the lead is $0.75 over random, $0.17 over LendingClub's grade and only $0.06 over the simpler model. In total dollars, the lead over logistic regression is not clear at all.

### E. The same at both approval levels

- **Visual:** Table. **Columns:** `comparison`, `rule`, `Profit per $100`, `XGBoost lead per $100`, `Lead 95% range`.
- **Rename** them: `Level`, `Rule`, `Per $100`, `XGBoost's lead`, `95% range`.
- **Format > Totals:** off. The rules pick from the same loans, so a total would mean nothing.
- **Order:** click the `Level` heading, then hold Shift and click `Per $100` until its arrow points down.
- **Title:** `At the app's own cutoff, the lead over grade is not clear`
- **Subtitle:** `Profit per $100 lent, 2015 loans. A range that includes $0 means no clear winner.`
- **Takeaway:** at the app cutoff the lead over grade is $0.03, with a range from -$0.03 to $0.09.

### F. Default rate by month

- **X-axis:** `loans_by_month[month]` (if it shows a Date Hierarchy, click its arrow and pick `month`). **Y-axis:** `Default rate`. **Legend:** `period`.
- **Lines** (pick each series): training light grey `#A0A0A0`, 2014 mid grey `#666666`, 2015 black `#191919`. **Legend** at the top.
- **Y-axis:** minimum 0. Turn both axis titles off. **Tooltips:** add `loans` (Sum).
- **Title:** `Defaults rose from 12.7% in the training years to 14.9% in 2015`
- **Subtitle:** `Share of loans not repaid, by month of issue`
- **Takeaway:** the model learned in better years than the one it was tested on.

### G. Decisions by month

- **X-axis:** `loans_by_month[month]`. **Y-axis, in this order:** `Approve share`, `Review share`, `Reject share`.
- **Columns:** approve `#84B9F3`, review `#257DE0`, reject `#0E3D7E`. Darker means riskier. **Legend** at the top.
- **Y-axis:** minimum 0, maximum 1. Turn both axis titles off.
- **Title:** `The rule approves about 8 in 10 loans every month`
- **Subtitle:** `2014 loans helped set the rule, so only 2015 is a test. Training years are left out.`
- **Takeaway:** in 2015 it approves 81%, sends 10% to a person and rejects 9%. The split hardly moved while real returns fell, so watching decisions alone would not have shown the problem.

### H. Riskiest groups

- **Y-axis:** `segments_2015[segment]`. **X-axis:** `Segment default rate`.
- **Filters pane:** open `segment`, set **Filter type** to **Top N**, **Top 10**, drag `Segment default rate` into **By value**, press **Apply filter**.
- **Order:** the **...** menu, **Sort axis > Segment default rate**, **Sort descending**.
- **Analytics:** **X-Axis constant line**, value `0.149`, black, named `All 2015 loans`.
- **Bars:** grey `#666666`. **Data labels:** on. Turn both axis titles off. **Tooltips:** add `loans` (Sum) and `Segment profit per $100`.
- **Title:** `Small business loans default most: 23%, against 15% overall`
- **Subtitle:** `Ten riskiest groups by purpose, income and FICO score, 2015. The line is all loans.`
- **Takeaway:** small business is the riskiest group shown, but there are only 2,425 such loans. The groups overlap: one loan can be in a purpose, an income and a FICO group. Purposes with under 300 loans are hidden (189 loans in all). These are patterns, not causes.

### I. Small print

Text box, 9 point: `Profit is simulated on past loans. It covers the whole 3-year loan and ignores the lender's funding and operating costs. The 95% ranges treat loans as independent, so they are probably too narrow. 147 loans from 2015 without a final outcome are left out.`

## 7. Check it before you share it

- The five numbers in B match step 6, and E shows `-$0.03 to $0.09` for grade at the app cutoff.
- No chart shows **(Blank)** or a warning sign.
- Titles are not cut off. If one is, make the visual a little taller.
- Do not add stronger claims than the titles above. XGBoost beats grade and random at 70% approval. It barely beats logistic regression.

Then save screenshots in `dashboard/`.
