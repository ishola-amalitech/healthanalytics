# Storage assessment for HealthTech Analytics

**To** Dr. Efua Mensah, Director of Clinical Informatics

**Recommendation.** Keep the four leadership reports on the separate
PostgreSQL reporting layer. Continue loading complete extracts, so the
reports can run independently of the live clinical database. The lab
requires PostgreSQL and keeps analyst reporting and schema changes off
the live clinical database. The benchmark confirms that the current
reporting design can preserve the four answers at both tested scales.
[Lab brief](../lab_brief.md) · [Reporting benchmark](05-reporting-performance.md)

## Would clinical database indexes solve the problem?

An index helps PostgreSQL find a small set of matching rows without reading
the entire table. For example, an index beginning with patient ID and then
admission date could help a query looking for one patient's visits in a date
range. That is a candidate for a controlled test on an extract or the
reporting database if that access pattern needs tuning. Every extra index
takes storage and adds maintenance work when rows change. Reports that scan
most encounters and group them by specialty or month may still need to read
and aggregate much of the data.
[PostgreSQL index trade-offs](https://www.postgresql.org/docs/16/indexes.html) · [Multicolumn indexes](https://www.postgresql.org/docs/16/indexes-multicolumn.html)

An index on the live clinical database would still leave analysts relying
on that database's availability and resources. It would also leave the
underlying reporting decisions in place, such as how to count repeated
diagnosis–procedure pairs or where to put unmatched bills. The lab
measurements compared the unchanged clinical extract with the reporting
layer. They give us no measured speedup for any proposed clinical index.
[Clinical baseline](03-baseline-performance.md) · [Reporting definitions](02-reporting-definitions.md)

At 12×, the reporting approach cut the warm median for diagnosis–procedure
combinations from 8.64 seconds to 0.51 seconds and readmissions from 7.46
seconds to 1.13 seconds. At 4×, activity and revenue originally ran slower
on the reporting layer. In a separate controlled test, updating the
reporting date and specialty statistics improved revenue from 0.891 to
0.315 seconds. Activity still sorted on disk. These are reasons to check
the plan and statistics on the reporting side before adding indexes.
[Measured results and statistics follow-up](05-reporting-performance.md)

## Where document and key-value stores could fit

| Workload | Why the model fits | Recommendation for HealthTech |
|---|---|---|
| Read one encounter summary or questionnaire by its ID, with optional sections that vary by record | A document can store the sections and related items together, so an application can retrieve the whole record in one read. Embedding works well for related data that is normally read with its parent and has a manageable size. | A reasonable document-shaped workload if it becomes a requirement. PostgreSQL `jsonb` can hold a flexible payload alongside typed identifiers, so HealthTech can support this within the existing stack. Keep reporting measures in their fact tables. |
| Serve a frequently repeated, already computed dashboard response by report name, filters, and batch ID | A key-value cache can return a whole result for an exact key without rerunning the query. Expiration limits how long entries remain, and including the published batch ID keeps a previous result from being reused for a newer batch. | A possible future use if repeated dashboard reads become a measured problem. A cache miss can read from PostgreSQL. The cache depends on the published reporting figures for correctness. |

[MongoDB document embedding](https://www.mongodb.com/docs/manual/data-modeling/embedding/) · [PostgreSQL JSON support](https://www.postgresql.org/docs/16/datatype-json.html) · [Redis cache-aside](https://redis.io/docs/latest/develop/use-cases/cache-aside/)

## Why the four reports should stay relational

- **Specialty activity** needs distinct patient counts across visits and
  consistent grouping by specialty, month, and visit type.
- **Diagnosis–procedure combinations** need an explicit rule for the
  many-to-many relationship. The reporting key guarantees that a normalized
  pair appears once per encounter.
- **Readmissions and provider history** compare events across dates. The
  design retains the eligibility and return flags per visit and prevents
  overlapping assignment periods for one provider.
- **Revenue** needs each bill counted once, with missing links visible and
  totals that reconcile to the extract. The refresh publishes the related
  reporting tables together after validation.

MongoDB supports embedded documents, references, and transactions. We
could model these reports there, but the move would require rebuilding and
revalidating the pair, history, and billing rules. Embedding gives a clear
benefit when the common request is for the whole document. The leadership
reports group events across many patients and visits and already have a
verified relational design. Keep the authoritative reports in PostgreSQL.
[MongoDB document relationships](https://www.mongodb.com/docs/manual/applications/data-models-relationships/) · [MongoDB transactions](https://www.mongodb.com/docs/manual/core/transactions/) · [Refresh verification](04-reporting-refresh.md)
