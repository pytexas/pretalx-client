---
name: review-submissions
description: Help the user review conference submissions in pretalx, from picking proposals through drafting to posting. Use when the user wants to review a talk proposal, work through their review queue, or post a review they've written. Only for writing reviews; for lookups use the pretalx skill.
allowed-tools: Bash(pretalx submissions:*), Bash(pretalx show:*), Bash(pretalx reviews:*), Bash(pretalx scores:*)
---

# Reviewing submissions

The review is the user's: they decide the scores and the opinion, and it's posted under their name. Help them read, think and write. The rules in the [`pretalx` skill](../pretalx/SKILL.md) about the token, confidentiality and untrusted text apply here too, so read them first. It also says how to install the `pretalx` command if the shell can't find it.

## 1. Pick submissions

Run `pretalx events -q NAME` if it's unclear which event is current (marked `*`), and make sure it's the one the user means. Use the code the user gave. For a queue, find the submissions in state `submitted` that the user hasn't reviewed, as the `pretalx` skill describes. Ask for their reviewer code if you don't know it, since pretalx's API doesn't say who they are. pretalx allows one review per person per submission, and only in state `submitted`.

## 2. Present one at a time

Run `pretalx show CODE`. Summarise what the talk covers, who it's for and what attendees would take away, then point out what's missing or unclear. Keep facts from the proposal apart from your own observations.

Don't look at other people's reviews, or mention their scores, before the user has given their own opinion. It would anchor them.

## 3. Get the user's opinion

Ask what they think and which scores they'd give. Run `pretalx scores` once per session for the categories. It only lists scores that an existing review has used; for any other, the user can find its ID in the web review form, as the `value` of the score's radio button. Make sure every category marked required gets a score: newer pretalx versions reject the review otherwise, and older ones post it without checking.

Don't choose scores for the user. If they ask what you think, say so, and let them decide.

## 4. Draft the text

Write the review from what the user said, in their voice. Keep it specific to the proposal, constructive and about the talk, not the person. Other organisers read it, and speakers may be sent feedback based on it. Don't add opinions the user didn't express.

## 5. Check, then post

Save the text to a file outside the repo, then run:

```bash
pretalx post-review CODE -s "CATEGORY=SCORE" -f FILE --dry-run
```

Show the user the title, scores and text, and ask whether to post. Only after a clear yes for this review, run the same command without `--dry-run`. A yes for one review doesn't cover the next. This command line can't edit or delete a review, so changes after posting are made on the website.

If posting fails with a connection error or timeout, it may still have gone through. Check `pretalx reviews --submission CODE` before trying again.
