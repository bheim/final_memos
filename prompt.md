## The goals

I'm conducting analysis on how AI has shaped research across different disciplines. To that end, I'm using OpenAlex to pull data on research papers. 
$$
*Y**ift* = α + β1(Post*t* × AIPropensity*f*) + γ**X***ift* + δ*f* + θ*t* + ε*ift*
$$


$$*Y**ift* = α + β1(Post*t* × AIPropensity*f*) + γ**X***ift* + δ*f* + θ*t* + ε*ift*$$

*Y**ift* = outcome for paper *i* in field *f* at time *t* (disruption index)

Post*t* = 1 if published between January, 2023 and June, 2023

AIPropensity = field-level LLM marker word prevalence, which is the difference of LLM words used the year prior and the year after the introduction of GPT 3.5

**X***ift* = paper-level controls (number of authors, journal impact factor, open access status, author career stage)

δ*f* = field fixed effects

θ*t* = time fixed effects

β1 = coefficient of interest — captures how disruption is modulated by AI exposure

Ultimately, we will use this AI propsensity measure from January to April (which we will take as a propensity to adopt GPT-3.5 in a field) to then use the introduction of GPT 4 as a shock - we will measure the effect of GPT 4 from September, 2024 through March, 2025.

This is ultimately what we want to measure. Today, however, we're doing something slightly more basic. We will then use the introduction date of 

### How Today's Work Fits In

We need to capture data on papers in different industires on OpenAlex. No matter whether we change the cutoff dates or anything else, we will need to capture a whole lot of papers and the data on them.

We will want to capture papers in a few different time windows. Pre-GPT 3.5 -> March 2023 through December 2023. Post GPT-3.5 -> January 2024 through June 2024. Finally, we want to look at Post GPT 4.0 which will be September 2024 through March 2025.

For each of these, you need to conduct the Kobak analysis and pull as much data as possible on the papers. We will use these data in our regression so be sure to do this.

**Disruption index**

One quirk of our analysis is what is called the disruption index. The disruption index is determined as follows. If we're analyzing paper B, we take the total number of citations for paper B - let's call this CB. We then look at what paper B cites, which we'll call set A. We then look at the total set of papers that cite a paper in set A, which we'll call set C. To calculate the disruption metric, we do it as follows:

(CB - C)/(CB + C), but we have to make sure we don't double count in the denominator so make sure to take the union of CB and C to get its total size.

### What you do

So, as I shared, on each paper, pull all of the information as well as the information necessary to compute the disruption index. I'd suggest using linked databases to keep track of this all. We want to do this across 8 different fields:

1. Computer Science
2. Business & Management
3. Psychology
4. Biology
5. chemistry
6. Arts & Humanities
7. Physics
8. Mathematics

Please read the context from the other directions to see how we can grab these fields.