from fixture import benchmark_queries, fixture_jobs, reference_answer


def test_twelve_rows_noon_utc_unique_urls():
    jobs = fixture_jobs()
    assert len(jobs) == 12
    assert len({j.url for j in jobs}) == 12
    assert all(j.url.startswith("https://") and ".example.invalid/" in j.url for j in jobs)
    assert all(j.date_added.hour == 12 and j.date_added.utcoffset().total_seconds() == 0 for j in jobs)
    assert fixture_jobs() == jobs  # deterministic


def test_direct_reference_counts_and_ids():
    q1, q2, q3, q4 = benchmark_queries()
    assert [len(reference_answer(q)) for q in (q1, q2, q3, q4)] == [10, 3, 3, 5]
    assert [j.job_id for j in reference_answer(q2)] == ["A5", "A6", "B4"]
    assert [j.job_id for j in reference_answer(q4)] == ["A5", "A6", "B4", "C1", "C2"]
