# PV nowcasting on EarthPV: a plan, 2027-01-02

!!! note "PROPOSED, NOT APPROVED (2027-01-02)"

    No stage has been started. The values below are first estimates; the method and its limits are at the end.

**In short:** a forecasting service on top of EarthPV is worth building, with India as the goal and Sri Lanka as the trial run. In India it would be worth about $25-90 million and 0.6-1.4 million tonnes (Mt) of CO2 a year. The satellite nowcast comes last, not first. EarthPV's contribution is knowing roughly where solar sits in countries without a register. A map finer than 10 km added nothing measurable.

## Where it is worth most

| Country | Solar counted | Money a year | CO2 avoided a year | What decides it |
|---|---|---|---|---|
| China | [582 GW](https://www.enerdata.net/publications/daily-energy-news/chinas-installed-solar-capacity-surpasses-coal-first-time.html) distributed | $140-530M | 3-7 Mt | Access |
| India | [38.5 GW rooftop, 135 GW large plants](https://solarquarter.com/2026/12/15/indias-solar-capacity-crosses-180-gw-in-november-2026-adding-around-44-gw-during-january-november/) | $25-90M | 0.6-1.4 Mt | Fresh satellite images |
| South Korea | [13.4 GW](https://www.energykor.com/p/zero-price-power-what-smp-at-0-won) the operator can't see live | $4-130M | up to 0.6 Mt | How well the operator already estimates it |
| Vietnam | [11.5 GW](https://vietnamnet.vn/en/rooftop-solar-slashes-billions-in-electricity-costs-for-businesses-2559112.html) rooftop | $9-36M | 0.1-0.3 Mt | Solcast already serves the operator |
| Pakistan | 3.6-16 GW | $3-56M | up to 0.2 Mt | How much of its 32 GW really lowers grid demand |
| Brazil | [11.8-14.6 GW](https://canalsolar.com.br/distribuidoras-irregularidades-gato-solar/) missing from the register | $7-31M | up to 0.1 Mt | Whether the gap is real (inspections confirmed 88 MW) |
| South Africa | [9.4 GW](https://www.ntcsa.co.za/wp-content/uploads/2026/10/Weekly_System_Status_Report_2026_w43.pdf) | $7-27M | 0.1-0.3 Mt | The operator's own figure is unverified |
| Philippines | [1.3-9.2 GW](https://ember-energy.org/app/uploads/2026/05/How-the-Philippines-rooftop-solar-surge-can-flip-the-energy-emergency-script.pdf) | $1-37M | up to 0.2 Mt | How much is on roofs |
| Sri Lanka | [2.5 GW](https://www.blackridgeresearch.com/news-releases/sri-lanka-s-installed-solar-capacity-crosses-3-070-mw-as-rid-operator-flags-grid-security-measures) | $4-13M | under 0.1 Mt | Small, but easy to test |

These values only appear if the grid operator acts on the forecast. For China and India's large plants, only the gain over current weather forecasts counts, and South Korea's low end does the same. Everywhere else, the operator is assumed to forecast none of this solar today.

### India, the goal

- **Rooftops give half the value from a fifth of the solar,** because grid operators [can't see their output](https://www.downtoearth.org.in/energy/as-rooftop-solar-scales-up-india-confronts-a-generation-blind-spot). This is the half EarthPV helps with. Live reporting, required of subsidised home systems since December 2025, will close part of that gap.
- **The large-plant half is an upper limit.** Those plants have live meters, and Open Climate Fix [already forecasts](https://www.openclimatefix.org/insights/accurate-forecasting-tools-are-essential-to-support-indias-renewables-boom) for Rajasthan's grid operator.
- **A rough map is enough.** The atlas does not measure small Indian roofs yet, but the ministry publishes [rooftop totals by state](https://mnre.gov.in/static/uploads/2026/12/06c017ce83d81ddc72fcfd3dec90f0d3.pdf). Spreading a total evenly over a state's main solar areas adds an error of 0.5% of capacity. Putting it at one point adds 1.9%, more than the forecast wins back (1.4%).
- **Fresh images decide the rest.** With weather forecasts alone, the middle estimate falls from $46 million to $15 million. The [free satellite product](https://lsa-saf.eumetsat.int/data/products/radiation/) was 84 minutes old when checked. Images under an hour old cost a service provider [€8,000 a year](https://www-cdn.eumetsat.int/files/2026-01/45173%20-%20Data_Policy.pdf). India's own [INSAT satellites](https://mosdac.gov.in/docs/INSAT-3DS_Operational_Products_V1.pdf) also publish sunlight values; how fast, and under which licence, is still open.
- **Shorter notice helps the large plants.** Their schedule changes take effect from about the 8th 15-minute block today. [Draft rules](https://powerpeakdigest.com/cerc-proposes-grid-code-amendments-2026/) would make it the 5th or 6th from April 2027.
- **Where to begin:** Maharashtra, Uttar Pradesh and Gujarat hold about half of the rooftop value.

### Sri Lanka, the trial run

- It has one operator, free fresh images and similar monsoon clouds. It also needs the same method: official area totals spread over roof area.
- Its rooftop solar compares with a night peak near 3 GW. The regulator calls the missing real-time view [a significant challenge](https://www.pucsl.gov.lk/wp-content/uploads/2026/03/Analysis-on-Rooftop-Solar-Integration-Industry-Growth-in-Sri-Lanka.pdf), and large owners were [asked to switch off](https://economynext.com/sri-lanka-urges-weekend-solar-shutdown-will-mandate-remote-disconnect-modems-276539/) in June 2026.
- The operator's own system is [due in June 2028](https://www.pucsl.gov.lk/wp-content/uploads/2026/08/LTPSDP-Interim-Report-2027_2029-V2.pdf), so the window is short. The energy minister says a renewable forecasting system [is already running](https://economynext.com/sri-lanka-moving-to-stabilize-electricity-grid-with-software-battery-storage-minister-270034/). Whether it covers rooftops is unknown.
- It needs our atlas first, which is next in the queue after Thailand.

### The others

- **China** is worth the most, but an outside service is unlikely to get the grid data or the contract. That is a judgement, not a finding.
- **Pakistan** needs the map more than the nowcast (next section).
- **South Africa** avoids the most carbon of the smaller prizes, because its grid runs on coal. Free satellite sunlight there was 24 minutes old.
- **Brazil** has a public register, but its grid operator believes part of the solar is missing from it. EarthPV could check that for roofs above 400 m².
- **The Philippines** imported 9.2 GW of panels in 16 months against about 1.3 GW of known rooftop solar. Measuring how much is on roofs comes first.
- **Vietnam's** grid operator [works with Solcast](https://aws.amazon.com/blogs/publicsector/solcast-solar-irradiance-forecasting-for-the-solar-powered-future/) already.
- **Not now:** Japan and Germany would beat India on money, but their operators already forecast rooftop solar. So do those of the US, Britain, Belgium and the Netherlands. Cyprus has too much solar rather than unseen solar. Yemen and Nigeria are mostly off-grid. In Ukraine, publishing output is a security risk.

## The map may be worth more than the nowcast

- One extra gigawatt of solar in India avoids 1.2-1.6 Mt of CO2 a year, which matches or beats the whole nowcast.
- Pakistan's revised power plan [saves an estimated $17 billion](https://tribune.com.pk/story/2569681/revised-igcep-saves-17b-power-division) by cutting about 7,000 MW of projects. Another [1,832 MW of hydropower](https://profit.pakistantoday.com.pk/2026/07/03/ppib-puts-1832mw-hydropower-projects-on-hold-as-rooftop-solar-cuts-demand) is on hold as rooftop solar cuts demand. Decisions like these depend on knowing how much solar already exists.

## Stages

Each stage must pass its check before the next one starts.

1. **Hourly solar history.** Atlas cells times satellite sunlight. Start with Britain and [Belgium](https://opendata.elia.be/explore/dataset/ods032/), where regional output is public, then Sri Lanka, India and Pakistan. *Check:* national error under 2% of capacity over a full year (March to September in Britain gave 1.8%). The PyPSA studies need this series anyway.
2. **Day-ahead forecast.** Weather forecasts weighted by atlas cells, published as plain files. Open Climate Fix's [global forecast](https://github.com/openclimatefix/global-solar-forecast) puts each country's solar at one central point. Compared with ten cities, that alone was off by 9% of capacity in Sri Lanka and 11% in South Africa, so our weights are worth offering to them. *Check:* beats the central point on British and Belgian data.
3. **Demand net of solar.** Learn from an operator's hourly demand how much of the mapped capacity really lowers it. *Check:* at least 10% less daytime demand error on months not used for fitting.
4. **Satellite nowcast for the next 3 hours, only once an operator wants it.** Korea's [GK-2A images](https://registry.opendata.aws/noaa-gk2a-pds/) are free, about 23 minutes old, and cover Sri Lanka and the Philippines. India needs the paid Meteosat images. Either must be turned into sunlight values first. A crude attempt with GK-2A was off by about 3% of capacity across Sri Lanka, half the error of assuming an average sky. *Check:* a month of live running that beats both the day-ahead forecast and "the clouds stay as they are".

Stages 1 and 2 take about two to three hours of agent work, plus two to three days of waiting on free download limits. Stage 4 needs a small rented server.

## What changed from the first draft

The first draft, which is not in this repository, proposed a nowcast for two German regions, with Pakistan next.

- **Its main test asked the wrong question:** whether a 1 km map beats a 10 km map by 3%. On a box in eastern England, 2.5 km was no better than 10 km at 30 minutes ahead, even assuming the finest map is exactly right.
- **Having a map at all is what helps.** Over Britain's 14 grid areas, the atlas map was 38% closer to [published output estimates](https://www.solar.sheffield.ac.uk/pvlive/) than one central point per area, but only 6% closer than an even spread.
- **It predicted panel output, but a control room needs demand net of solar.** Adding solar cut the day-ahead error of a simple demand forecast by 48% in Britain. In Pakistan it cut 0.5%, which is within noise.
- **Germany can't show what EarthPV adds.** 52 of the atlas's 86 GWp there are fitted to the German register, which already lists the systems.
- **Its ramp alarm would fire on clear days.** Without any cloud, output already moves by up to 11-12% in 30 minutes. The draft's threshold was 10%.
- **It asked for data we lack and rebuilt what exists.** There is no tilt, inverter size or start date per system. `cutout_layout.py` already splits atlas capacity onto weather grids, and [Sunflow](https://github.com/dmidk/sunflow) already gives uncertainty ranges.
- **Kept:** testing forecasts exactly as issued, uncertainty ranges, dated inputs, publishing negative results.

## How the values were estimated

- **Error.** Yesterday's output, a corrected day-ahead weather forecast and a satellite image 1.5 hours old were each compared with satellite sunlight, in 17 countries over four to six months of 2026.
- **Gain over yesterday's output,** in % of installed capacity averaged over all hours: South Korea 5.1, South Africa 2.7, the Philippines 2.4, Vietnam, Sri Lanka and Pakistan 2.1, Brazil 2.0, India's rooftops 1.4. **Gain over current weather forecasts:** China 1.0, South Korea 0.5, India's large plants 0.4.
- **Energy** is capacity times gain times 8,760 hours, cut by a fifth because the satellite data was both input and yardstick.
- **Value.** Each avoided MWh of error is taken to save 8-30% (middle 15%) of the cost of generating a MWh, and 8-19% (middle 12%) of its CO2. The low ends and the top CO2 figure are derived from [a study of the US Southeast](https://escholarship.org/uc/item/3gw104d7). The 30% is a judgement.
- **Assumed cost and CO2 per MWh,** not sourced: India $40 and 0.95 t, China $45 and 0.88 t, South Korea $90 and 0.6 t, Vietnam $70 and 0.85 t, Pakistan $80 and 0.55 t, Brazil $50 and 0.25 t, South Africa $50 and 1.0 t, the Philippines $80 and 0.8 t, Sri Lanka $120 and 0.75 t.
- **Cross-check.** For Britain the method gives $4-17 million, inside the [£1-60 million](https://www.neso.energy/document/353521/download) its operator and Open Climate Fix estimated. No Indian study turned up.

### Limits

- Outside India, each region was sampled at only 2 to 10 points. In five Indian states, using 3 points instead of 5 to 9 overstated the gain by 20% on average, so the other countries lean high against India.
- An operator who corrects its demand forecast during the day already catches some of this value.
- The demand tests used observed sunlight as if it were a perfect forecast, so real gains will be smaller.
- The resolution test is one box in one month. The Korean satellite test is two days in January 2027, checked against EUMETSAT's late LSA SAF product, not ground sensors.
- Small island grids other than Sri Lanka are not screened. Taiwan and Turkey deserve a closer look.
- The scripts behind these figures are not in the repository yet.

Weather forecasts and satellite sunlight: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0). British demand: Supported by National Energy SO Open Data.

## Open decisions

1. Approve India as the goal and Sri Lanka as the trial run.
2. Who contacts Sri Lanka's grid operator, the Asian Development Bank's rooftop project there, and Open Climate Fix about India's rooftops.
