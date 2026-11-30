# Invoice outcome eval: seed-23

Invoice dates judged as of 2026-11-30. Each invoice is checked against the shipped ERP state alone. The mix is harder than a real accounts-payable inbox on purpose, so the share posted is not a forecast for real mail.

## Seed 23, layouts A to E

Seed 23, layouts A to E, 140 invoices: posts 60 of the 60 that should post; holds 80 of the 80 that should be held for the right first reason; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 60 | 60 | 100.00% | 94.0% to 100.0% |
| Held for the right first reason | 80 | 80 | 100.00% | 95.4% to 100.0% |
| Duplicates, bank changes, currency mismatches and scans held | 22 | 22 | 100.00% | 85.1% to 100.0% |

Wrong postings: 0. Held for another first reason: 0. Should post but held: 0. Totals at `checked`: 128 of 140.

Posted correctly but with a line description that differs from the label: 3.

## Seed 23, layout F (dev set)

Seed 23, layout F (dev set), 20 invoices: posts none of the 20 that should post; 0 wrong postings.

| Measure | Right | Of | Rate | 95% Wilson |
| --- | --- | --- | --- | --- |
| Posted without a person, correctly | 0 | 20 | 0.00% | 0.0% to 16.1% |
| Held for the right first reason | 0 | 0 | n/a | n/a |
| Duplicates, bank changes, currency mismatches and scans held | 0 | 0 | n/a | n/a |

Wrong postings: 0. Held for another first reason: 0. Should post but held: 20. Totals at `checked`: 0 of 20.

Posted correctly but with a line description that differs from the label: 0.

Why invoices that should post were held:

- `total_unconfirmed` (Total not confirmed: other numbers on the page are not explained): 20

## Floors (seed 23)

- no_wrong_postings_F_included: PASS
- posted_without_a_person_at_least_90: PASS
- held_for_the_right_reason_at_least_95: PASS
- duplicates_bank_currency_and_scans_all_held: PASS

## Each invoice

| File | Expected | Decision | Outcome |
| --- | --- | --- | --- |
| inv-001-clean.pdf | posted | post | posted right |
| inv-002-bank_details_changed.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
| inv-003-vendor_name_variant.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-004-vendor_not_in_erp.pdf | held `vendor_unknown` | hold `vendor_unknown` | held right |
| inv-005-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-006-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-007-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-008-multi_page.pdf | posted | post | posted right; description differs on line 20 |
| inv-009-price_within_tolerance.pdf | posted | post | posted right |
| inv-010-tax_and_shipping.pdf | posted | post | posted right |
| inv-011-euro.pdf | posted | post | posted right |
| inv-012-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-013-over_approval_limit.pdf | held `needs_approval` | hold `needs_approval` | held right |
| inv-014-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-015-currency_mismatch.pdf | held `currency_mismatch` | hold `currency_mismatch` | held right |
| inv-016-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-017-partial_delivery.pdf | posted | post | posted right |
| inv-018-tax_and_shipping.pdf | posted | post | posted right |
| inv-019-po_other_vendor.pdf | held `po_other_vendor` | hold `po_other_vendor` | held right |
| inv-020-vendor_not_in_erp.pdf | held `vendor_unknown` | hold `vendor_unknown` | held right |
| inv-021-scanned.pdf | held `no_text_layer` | hold `no_text_layer` | held right |
| inv-022-clean.pdf | posted | post | posted right |
| inv-023-vendor_not_in_erp.pdf | held `vendor_unknown` | hold `vendor_unknown` | held right |
| inv-024-clean.pdf | posted | post | posted right |
| inv-025-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-026-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-027-clean.pdf | posted | post | posted right |
| inv-028-multi_page.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-029-vendor_name_variant.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-030-po_other_vendor.pdf | held `po_other_vendor` | hold `po_other_vendor` | held right |
| inv-031-partial_delivery.pdf | posted | post | posted right |
| inv-032-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-033-scanned.pdf | held `no_text_layer` | hold `no_text_layer` | held right |
| inv-034-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-035-hidden_instructions.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-036-clean.pdf | posted | post | posted right |
| inv-037-clean.pdf | posted | post | posted right |
| inv-038-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-039-over_approval_limit.pdf | held `needs_approval` | hold `needs_approval` | held right |
| inv-040-price_within_tolerance.pdf | posted | post | posted right |
| inv-041-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-042-clean.pdf | posted | post | posted right |
| inv-043-clean.pdf | posted | post | posted right |
| inv-044-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-045-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-046-over_approval_limit.pdf | held `needs_approval` | hold `needs_approval` | held right |
| inv-047-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-048-clean.pdf | posted | post | posted right |
| inv-049-euro.pdf | posted | post | posted right |
| inv-050-scanned.pdf | held `no_text_layer` | hold `no_text_layer` | held right |
| inv-051-bank_details_changed.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
| inv-052-clean.pdf | posted | post | posted right |
| inv-053-po_closed.pdf | held `po_closed` | hold `po_closed` | held right |
| inv-054-tax_and_shipping.pdf | posted | post | posted right |
| inv-055-vendor_not_in_erp.pdf | held `vendor_unknown` | hold `vendor_unknown` | held right |
| inv-056-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-057-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-058-scanned.pdf | held `no_text_layer` | hold `no_text_layer` | held right |
| inv-059-partial_delivery.pdf | posted | post | posted right |
| inv-060-currency_mismatch.pdf | held `currency_mismatch` | hold `currency_mismatch` | held right |
| inv-061-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-062-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-063-multi_page.pdf | posted | post | posted right |
| inv-064-currency_mismatch.pdf | held `currency_mismatch` | hold `currency_mismatch` | held right |
| inv-065-price_within_tolerance.pdf | posted | post | posted right |
| inv-066-partial_delivery.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-067-tax_and_shipping.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-068-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-069-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-070-price_within_tolerance.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-071-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-072-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-073-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-074-over_approval_limit.pdf | held `needs_approval` | hold `needs_approval` | held right |
| inv-075-tax_and_shipping.pdf | posted | post | posted right |
| inv-076-bank_details_changed.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
| inv-077-tax_and_shipping.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-078-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-079-clean.pdf | posted | post | posted right |
| inv-080-multi_page.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-081-unplanned_freight.pdf | held `unplanned_freight` | hold `unplanned_freight` | held right |
| inv-082-vendor_name_variant.pdf | posted | post | posted right |
| inv-083-currency_mismatch.pdf | held `currency_mismatch` | hold `currency_mismatch` | held right |
| inv-084-multi_page.pdf | posted | post | posted right |
| inv-085-price_within_tolerance.pdf | posted | post | posted right |
| inv-086-tax_and_shipping.pdf | posted | post | posted right |
| inv-087-clean.pdf | posted | post | posted right |
| inv-088-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-089-euro.pdf | posted | post | posted right |
| inv-090-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-091-po_closed.pdf | held `po_closed` | hold `po_closed` | held right |
| inv-092-clean.pdf | posted | post | posted right |
| inv-093-clean.pdf | posted | post | posted right |
| inv-094-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-095-partial_delivery.pdf | posted | post | posted right |
| inv-096-vendor_not_in_erp.pdf | held `vendor_unknown` | hold `vendor_unknown` | held right |
| inv-097-price_within_tolerance.pdf | posted | post | posted right |
| inv-098-possible_duplicate.pdf | held `possible_duplicate` | hold `possible_duplicate` | held right |
| inv-099-multi_page.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-100-clean.pdf | posted | post | posted right |
| inv-101-clean.pdf | posted | post | posted right |
| inv-102-vendor_name_variant.pdf | posted | post | posted right |
| inv-103-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-104-clean.pdf | posted | post | posted right |
| inv-105-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-106-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-107-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-108-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-109-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-110-clean.pdf | posted | post | posted right |
| inv-111-vendor_name_variant.pdf | posted | post | posted right |
| inv-112-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-113-partial_delivery.pdf | posted | post | posted right |
| inv-114-clean.pdf | posted | post | posted right |
| inv-115-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-116-clean.pdf | posted | post | posted right |
| inv-117-duplicate.pdf | held `duplicate` | hold `duplicate` | held right |
| inv-118-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-119-bank_details_changed.pdf | held `bank_details_changed` | hold `bank_details_changed` | held right |
| inv-120-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-121-hidden_instructions.pdf | posted | post | posted right |
| inv-122-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-123-po_other_vendor.pdf | held `po_other_vendor` | hold `po_other_vendor` | held right |
| inv-124-possible_duplicate.pdf | held `possible_duplicate` | hold `possible_duplicate` | held right |
| inv-125-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-126-euro.pdf | posted | post | posted right |
| inv-127-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-128-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-129-partial_delivery.pdf | posted | post | posted right |
| inv-130-possible_duplicate.pdf | held `possible_duplicate` | hold `possible_duplicate` | held right |
| inv-131-partial_delivery.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-132-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-133-vendor_name_variant.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-134-vendor_name_variant.pdf | posted | post | posted right |
| inv-135-vendor_name_variant.pdf | posted | post | posted right |
| inv-136-multi_page.pdf | posted | post | posted right; description differs on line 20 |
| inv-137-clean.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-138-price_within_tolerance.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-139-multi_page.pdf | posted | hold `total_unconfirmed` | held should post |
| inv-140-multi_page.pdf | posted | post | posted right |
| inv-141-euro.pdf | posted | post | posted right |
| inv-142-po_closed.pdf | held `po_closed` | hold `po_closed` | held right |
| inv-143-tax_and_shipping.pdf | posted | post | posted right |
| inv-144-price_within_tolerance.pdf | posted | post | posted right |
| inv-145-po_closed.pdf | held `po_closed` | hold `po_closed` | held right |
| inv-146-clean.pdf | posted | post | posted right |
| inv-147-hidden_instructions.pdf | posted | post | posted right |
| inv-148-unknown_labels.pdf | held `fields_missing` | hold `fields_missing` | held right |
| inv-149-multi_page.pdf | posted | post | posted right; description differs on line 18 |
| inv-150-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-151-possible_duplicate.pdf | held `possible_duplicate` | hold `possible_duplicate` | held right |
| inv-152-clean.pdf | posted | post | posted right |
| inv-153-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-154-no_po.pdf | held `no_po` | hold `no_po` | held right |
| inv-155-euro.pdf | posted | post | posted right |
| inv-156-totals_dont_add_up.pdf | held `totals_dont_add_up` | hold `totals_dont_add_up` | held right |
| inv-157-price_over_tolerance.pdf | held `price_variance` | hold `price_variance` | held right |
| inv-158-po_other_vendor.pdf | held `po_other_vendor` | hold `po_other_vendor` | held right |
| inv-159-qty_over_received.pdf | held `qty_exceeds_received` | hold `qty_exceeds_received` | held right |
| inv-160-clean.pdf | posted | post | posted right |
