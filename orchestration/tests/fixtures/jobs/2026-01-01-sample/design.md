# Design

## Why

The sample job shows the file format every phase skill copies.

## Goals

- test_jobs.py holds a greeting constant.

## Non-goals

- Localisation.

## Anti-goals

- No new dependency.

## Constraints

- Python standard library only.

## Approach

One constant in test_jobs.py and one unit test that imports it.

## Decisions

- His: approach A. My call: the constant is named GREETING.

## Research

- FOUND: test_jobs.py holds one value (source: test_jobs.py:1, 2026-01-01)
- INFERRED: a constant is enough for one greeting (source: the size of test_jobs.py)

## Left to the builder

The exact greeting text.
