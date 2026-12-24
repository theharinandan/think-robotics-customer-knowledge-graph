# Reference data

`pincodes.csv.gz`: 19,587 India Post PIN codes with district, state and mean post-office coordinates.
Derived from the npm package `india-post-pincode` 1.0.0 (MIT, Copyright (c) 2026 Storyowl), which aggregates
India Post office records. A PIN's district is the majority vote of its post offices, so border PINs can be
approximate. Coordinates that were missing (28) or more than 150 km from their 3-digit PIN neighbourhood (1,465 errors in
the source) were replaced by the neighbourhood median and flagged `approx`. PIN 560106 (Yelahanka Satellite Town) was
missing from the source and added by hand, so treat "not listed" as "check it", not as "does not exist".
It is reference data only: SUTRA uses it to place customers on a map, plan visits and repair mistyped PINs,
never as proof of who a customer is.
