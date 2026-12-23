---
name: review-queue
description: Work through the user's unreviewed PyTexas submissions one at a time, with the speaker hidden, a take on each review question, and two draft reviews to pick from.
argument-hint: "[EVENT] [skip TRACK OR TYPE...]"
disable-model-invocation: true
allowed-tools: Bash(pretalx --version), Bash(pretalx events:*), Bash(pretalx submissions:*), Bash(pretalx show:*), Bash(pretalx reviews:*), Bash(pretalx scores:*), AskUserQuestion
---

# Review queue

Go through the submissions the user hasn't reviewed yet, one at a time, and draft a review for each. Arguments: $ARGUMENTS

Follow the [`review-submissions` skill](../review-submissions/SKILL.md) and the rules in the [`pretalx` skill](../pretalx/SKILL.md). This skill changes how you present each submission and draft the text. The scores and posting work as `review-submissions` describes.

## 1. Build the queue

- Use the event named in the arguments, or else the current one. Check it with `pretalx events -q NAME` if it's unclear.
- Ask for the user's reviewer code if you don't know it.
- Find the submissions in state `submitted` that they haven't reviewed, as the `pretalx` skill describes. Fetch the list once, with `--json`.
- Leave out any track or submission type the arguments say to skip, such as a leadership summit.
- Put tutorials first, then conference talks, then anything else. Tell the user how many of each there are, by title only.

## 2. Learn the user's voice

Run `pretalx reviews --reviewer CODE --full` once and read the user's own reviews. Match their length, tone and the kind of thing they point out. Don't read anyone else's reviews.

## 3. Present one submission

Run `pretalx show CODE` and give the user:

- **Title, type, track and duration.**
- **Summary:** the abstract, quoted as given.
- **Details:** the description, notes and answers to the event's questions, as given.
- **Outline:** as a table, with one row per part: time, topic, and what it covers, in the proposal's words. Leave a time blank if the proposal doesn't give one, rather than guessing.

Leave out anything that could identify the speaker: names, pictures, biographies, employers, social handles, links to their own sites, slides or videos, and past talks they name as their own. If the proposal's text has any of these, replace them with `[removed]`. Don't mention the speaker's gender, age or background.

## 4. Give your take

Give your view on each question below in a sentence or two, quoting the proposal where it helps. Keep it apart from the proposal's own text.

1. Does the talk have enough of a Python angle for a Python conference?
2. Is the topic relevant and sound for a broad audience, with a range of experience and interests?
3. Is any of it sponsor-like, such as promoting the speaker's product or employer?
4. Is there enough detail in the outline to be confident the speaker can deliver it in the time? A conference talk is 25 minutes of material plus 5 minutes of hosted Q&A, so its outline should fill about 25 minutes. A tutorial is 3 hours.
5. For a tutorial only: is there enough hands-on work to keep people interested for the whole 3 hours?

## 5. Offer two drafts

Write the review the user would most likely give, from your take and their past reviews, and the next most likely, such as a warmer or harsher one. Ask with the `AskUserQuestion` tool, with these options:

- the most likely draft, with its full text as the option's preview
- the next most likely draft, with its full text as the option's preview
- skip this submission for now

The user can also pick "Other" to give their own view. Redraft from what they say, and ask again. A draft is a suggestion: the user chooses it, edits it or replaces it.

## 6. Score, post and move on

Once the user has a text, ask for the scores and post as `review-submissions` describes, with its dry run and a clear yes for each review. Then go on to the next submission, saying how many are left. Stop when the queue is empty or the user wants to.
