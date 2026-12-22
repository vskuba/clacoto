# geo_address_style — an address the way a person writes it

> The task looks like "glue a street, a house and an apartment", and in that form it is solved
> by one line. The trouble is the same as with mail (`tool/email_address.md`): one line gives
> **monotony**, and monotony is visible at once. Five hundred orders of the shape
> `вул. Теремська, 12, кв. 45` differ only by digits and read like a list
> made by a script.

Search: address line for an order form, glue street house flat, address style variants, one line address like a person writes

<!-- pattern_lint: allow cyrillic — Ukrainian address strings are the tool's data -->

```python
from geo_.geo_address_style import geo_address_style

geo_address_style('вул. Теремська', '12', '45', 'Київ')
# 'вул. Теремська, 12, кв. 45'   ← or one of the forms below
```

Three hundred runs over one street give 247 distinct spellings:

```
Київ, Теремська, 42, кв. 102
вул. Теремська, 5
м. Київ, вул Теремська, 29, квартира 150
вул. Теремська 38, кв.139
Теремська, 41/90
вул Теремська, б. 22, кв. 39
вул.Теремська, 17, кв.102
```

## 1. Purpose

Write an address the way a person does, avoiding the monotony of one glued line.

## 2. Commands

```python
from geo_.geo_address_style import geo_address_style
```

## 3. How it works

```python
from geo_.geo_address_style import geo_address_style
geo_address_style('вул. Теремська', '12', '45', 'Київ')
# 'вул. Теремська, 12, кв. 45'   ← or one of the forms below
```
Three hundred runs over one street give 247 distinct spellings:
```
Київ, Теремська, 42, кв. 102
вул. Теремська, 5
м. Київ, вул Теремська, 29, квартира 150
вул. Теремська 38, кв.139
Теремська, 41/90
вул Теремська, б. 22, кв. 39
вул.Теремська, 17, кв.102
```

### 3.1 What changes

| What | Variants |
|-----|----------|
| street type | `вул.` · `вулиця` · `вул` · dropped entirely |
| comma after the street | yes · no |
| word before the house | none · `буд.` · `б.` |
| apartment | `кв. 45` · `кв.45` · `кв 45` · `/45` · `, 45` · `квартира 45` |
| city at the start | none · `Київ, ` · `м. Київ, ` |
| space after the dot | `вул. Х` · `вул.Х` |

### 3.2 ⚠⚠ The shares are not uniform, and this is the main thing

A uniform choice from six forms is as much a generator's sign as one form:
in a live stream "вул. Теремська, 12, кв. 45" occurs ten times more often than
"Теремська 12/45". The weights in the tables are tuned to this, and leveling them is forbidden.

### 3.3 ⚠⚠ The city in the line — rare

The shop's form has a separate "Місто" field, and a city in the address line duplicates
it. People still sometimes write it — hence the 12% share
(`GEO_ADDRESS_STYLE_CITY`), not zero and not a third. An empty `city` means "never
write it".

### 3.4 ⚠⚠ The slash form and corpus house numbers

"12/45" is a living apartment record. But to a house numbered "53/80" (a building
number) it does not fit: "53/80/45" reads as a typo. Such houses get only the
forms with a word — the check sits inside.

### 3.5 ⚠ Streets with the type at the end are untouched

«Андріївський узвіз», «Паркова алея», «Одеське шосе» — the type stands there after
the name, and moving it is forbidden (`geo_osm_address_street` knows the same
rule). Such streets pass as they are, only the rest changes.

### 3.6 ⚠ It is called once per record

Call it twice on the same house — get two different lines. If an address is shown
somewhere and sent somewhere, it must be built once, and the finished line kept
afterward.

## 4. Known problems

1. **Equal weights of forms** — monotony of another kind, equally visible
2. **The city in every line** — duplicates the form's separate field
3. **A repeated call on the same house** — one thing in the report, another at the receiver

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6b40e204
geo_address_style 38c2fecf  unverified
-->
