# Skill pattern — the shape of a plugin skill

> A skill is one folder under `skills/` with a `SKILL.md` file. Its front matter names it after
> the folder, describes it, and keeps the combined description inside the listing cap. Its commands
> and links point to things that exist.

Search: skill page shape, skill front matter, skill name matches folder, skill description cap, skill command module, skill relative link, skill unique name

The `lekalo14` validators for this kind live in `.lekalo14/validators/`; the command is
`lekalo14 check .`, described on [`pattern.md`](pattern.md) § 6. The plugin that ships the skill is
on [`pattern_plugin.md`](pattern_plugin.md).

## 1. What it is for

A skill is loaded by a plugin and shown to a reader as a name and a description. Without one shape,
the folder says one name and the front matter says another, a description grows past the listing
cap, a command names a module that was never installed, or a relative link points to a file that
was moved. The skill then either does not load or tells the reader to run something impossible.

## 2. What counts as one

A skill is a folder under `skills/` whose file is `SKILL.md`: `skills/<name>/SKILL.md`. A Markdown
file elsewhere is not a skill, and a folder under `skills/` without `SKILL.md` is a broken skill
rather than another kind of file. The plugin page checks that the folder has its `SKILL.md`; this
page checks the file.

## 3. Where it lives

A skill file sits at `skills/<name>/SKILL.md` inside a plugin repository. The folder name is the
skill name. The `lekalo14` validators are in `.lekalo14/validators/`; this page describes that kind.

## 4. The shape

The official skill reference says:

> "All fields are optional. Only `description` is recommended so Claude knows when to use the
> skill." The combined `description` and `when_to_use` text is truncated at 1,536 characters in
> the skill listing.
> — [Skills reference](https://code.claude.com/docs/en/skills)

Our rule is stricter: `name` and `description` are both required, and `name` must equal the folder
name and be lowercase kebab-case. The cap is the official 1,536 characters over `description` plus
`when_to_use`. The sample is a complete skill; the first line of the block names the file, and the
rest is the file:

~~~~markdown
<!-- file: skills/sample/SKILL.md -->
---
name: sample
description: Show a sample skill.
---

# Sample

Run the sample command:

```bash
python -m tool_.tool_find "sample"
```
~~~~

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `skill_name` | stop | `lekalo14` | the front matter name equals the folder name and is lowercase kebab-case | the folder is how the plugin finds the skill, and the name is what the reader sees |
| `skill_fields` | stop | `lekalo14` | `name` and `description` are present, and `description` plus `when_to_use` stays within 1,536 characters | a skill without its description is not discoverable, and a long one is cut off |
| `skill_command` | stop | `lekalo14` | every module named by `python -m` or `cct` in a code block or an inline code span exists in the project; one plain word (`pytest`, `find`) is not a layer module | a command that names a missing module is a dead end |
| `skill_link` | stop | `lekalo14` | every relative Markdown link leads to an existing file | a moved page leaves the reader with a broken link |
| skill name unique (`internal.value_unique`) | stop | `lekalo14` | the skill name appears once among the skills of one plugin | two skills with one name make the choice ambiguous |

## 6. Exceptions

To excuse a false alarm, add the skill file, the fault and a reason to
`.lekalo14/exceptions.yaml`; [`pattern.md`](pattern.md) § 6 gives the format. A reasonless entry is
rejected, and so is one that hides nothing. A missing command module is not a reason to allow the
rule: add the module or fix the command.

```yaml
skills/sample/SKILL.md:
  skill_command: the page shows a module from a plugin the reader installs first
```

The entry names the condition and why it is fair; a reason that hides a dead command is still
the reviewer's question.

## 7. Moving old ones

1. Move the skill to `skills/<name>/SKILL.md` with a lowercase kebab-case `<name>`.
2. Put `name: <name>` and a short `description` in the front matter.
3. Make every code block command name a module that exists in the plugin.
4. Fix every relative link or remove it.
5. Run `lekalo14 check .` and move the findings to zero.
