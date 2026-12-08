# Greenhouse Answer Key and Replay Audit

The [Greenhouse Software Engineer form](https://job-boards.greenhouse.io/greenhouse/jobs/8214721) was checked against these 18 expected controls. Expected values come from the selected synthetic profile and were specified independently of model output.

## Greenhouse answer key

| Form field | Profile key | Expected browser value or selection |
| --- | --- | --- |
| First Name | `first_name` | Avery / Jordan |
| Last Name | `last_name` | Example / Sample |
| Email | `email` | Selected profile email |
| Country | `country` | Canada |
| Phone | `phone` | Selected profile phone digits, allowing browser formatting |
| Location (City) | `city` | Toronto, Ontario, Canada |
| LinkedIn Profile | `linkedin_url` | Selected profile LinkedIn URL |
| Github profile | `github_url` | Selected profile GitHub URL |
| Time zone | `time_zone` | Eastern Time |
| Based in BC or Ontario | `bc_or_ontario_residence_status` | Yes, I'm currently based in Ontario. |
| Legal right to work in Canada | `canada_work_authorized` | Avery Yes / Jordan No |
| Employment restrictions | `employment_restrictions` | Avery No / Jordan Yes |
| Comfortable with salary range | `comfortable_with_salary_range` | Yes |
| How did you hear about the job? | `referral_source` | LinkedIn |
| Application policy acknowledgment | `acknowledge_application_policy` | Checked |
| Interview recording for fraud detection | `recording_fraud_detection` | Acknowledge / Confirm |
| Interview recording for evaluation and training | `recording_evaluation_and_training` | Do not consent |
| Resume/CV | `resume_path` | Local selection of the selected profile's résumé |

Count missing, incorrect, and unverified answers as failures. A successful browser readback earns credit when the field is also mapped to the expected profile value. The résumé check verifies that the browser accepted the selected local file. All scored runs stopped before final Submit.

## Jordan's replay

With Jordan selected, the winning workflow verified 18/18 answers in 7.202 seconds with zero model calls. Jordan's Canadian work authorization was **No**, the employment-restrictions answer was **Yes**, and the browser selected Jordan's résumé. [Replay log](logs/cf57985f-47d7-4b75-8a4a-5a43b6510f96.jsonl) · [Scored runs](greenhouse_benchmark_results.md)
