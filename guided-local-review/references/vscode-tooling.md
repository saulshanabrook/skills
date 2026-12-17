# VS Code review setup

Check the installed commands and schema before relying on them. These examples use CodeTour 0.0.61 and Local Review to Markdown 0.1.1.

## Make the comparison easy to find

For an existing checkout at the reviewed commit, use a branch comparison against the chosen base. Check that the comparison uses the intended starting tree. Local changes can make the editor differ from the reviewed revision. Avoid editing shared excludes or overwriting another tour.

For a disposable review of two local commits, create an isolated repository with the base checked out and the reviewed changes in its working tree. The following assumes a regular Git tree and an empty destination. Check paths for existing tracked tours and review files first.

```sh
base=$(git rev-parse --verify "$BASE^{commit}")
pin=$(git rev-parse --verify "$PIN^{commit}")
review=$(mktemp -d)
git init -q "$review"
git -C "$review" fetch -q --no-tags --depth=1 "$PWD" "$base"
git -C "$review" checkout -q --detach FETCH_HEAD
git diff --binary --full-index --no-renames "$base" "$pin" > "$review/.git/expected.patch"
git -C "$review" apply --index .git/expected.patch
test "$(git -C "$review" write-tree)" = "$(git rev-parse "$pin^{tree}")"
```

Use a shell that stops on error. The verified change appears in **Staged Changes**. To show it in **Changes**, run the following only inside this new copy, before adding local review files.

```sh
git -C "$review" reset --mixed -N HEAD
git -C "$review" diff --binary --full-index --no-renames > "$review/.git/actual.patch"
cmp "$review/.git/expected.patch" "$review/.git/actual.patch"
printf '\n/.tours/\n/.review/\n' >> "$review/.git/info/exclude"
```

Verify the diff again after adding the tour. Label both commits in the handoff. Here Git reports the base as HEAD. Exports include Git metadata when Git is available and the workspace is trusted. Check relative dependencies if navigation crosses repositories.

## Guide and annotate

Write `.tours/*.tour` files with distinct titles. Set `isPrimary` on the first chapter. Set `nextTour` to the exact title of the next chapter, omitting it from the last. Omit `ref` for editable workspace files. Use one-based lines. Check the [CodeTour documentation](https://github.com/microsoft/codetour) and installed schema for selections.

```json
{
  "title": "1. Which answers survive an error?",
  "isPrimary": true,
  "steps": [{
    "file": "tests/test_results.py",
    "line": 12,
    "title": "A failing second request",
    "description": "Check whether the caller received the first answer before the second request failed."
  }]
}
```

Start a tour from Explorer's CodeTour view. With [Local Review to Markdown](https://github.com/tmsdnl/vscode-local-review-md), select lines in a workspace file or on the editable side of a diff and run **Local Review: Add Review Note**. Historical documents and deleted lines lack an editable side. For a deletion, attach the note to a related live line and name the old path. Run **Local Review: Export Markdown** to save notes under `.review/`. The default export omits resolved and dismissed notes. Review excerpts and absolute paths before sharing. Keep the workspace available while the reviewer has unexported notes.

## Alternatives

Use a Plannotator Guided Review when the reviewer wants an Inbox verdict. Check the current guide brief for file-placement rules. For a native VS Code integration, `vscode.diff` can pair a historical file with an editable workspace document. A view hiding unrelated hunks needs a mapping back to real lines for notes and navigation. Test this before building a custom viewer.
