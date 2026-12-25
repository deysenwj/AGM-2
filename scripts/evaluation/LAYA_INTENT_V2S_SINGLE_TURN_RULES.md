# Laya Intent Evaluation v2s — Single-turn Rules

## Evaluation split

- 92 single-turn candidates: eligible for single-turn inference after label review.
- 18 multi-turn pending rows: excluded until preceding conversation fixtures are supplied.

## Distinguish the two fields

- `v2_requires_context`: the utterance needs a prior conversational antecedent to interpret its reference. This is dataset metadata.
- `v2_needs_clarification`: the assistant still needs information from the customer after using all available message/context. This is a behavioral target.

A message can need prior context without needing clarification once that context is supplied. Conversely, a standalone message can need clarification without requiring prior conversation.

## Semantic corrections in this revision

- `LAYA-PRODUCT_DETAIL-03` and `-07`: single-turn; ask which product/variant, but do not require prior history.
- `LAYA-PRICE_STOCK-09`: category-level meja kaca price query; search catalog candidates without requiring prior history.
- `LAYA-CLARIFICATION-03`: isolated 'Saya mau yang bagus' is unclear-domain/none and should trigger clarification.

## Safety of this preparation

This script does not run Laya, change application code, update Supabase, or deploy anything. All labels remain provisional. Do not present the 92-row slice as a final benchmark until the human label review is complete.
