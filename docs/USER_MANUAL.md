# code-constraints User Manual

This manual teaches you to use the web app of `cdec`. You start it with one command,
`cdec ui`. After that, you do every task in the browser.

The manual has two main procedures: one for a **brownfield** project (existing code) and
one for a **greenfield** project (new code).

For the commands behind each page, read the [CLI reference](CLI_REFERENCE.md). For a
lesson that uses the command line, read the [tutorial](TUTORIAL.md).

## Contents

1. [Start the web app](#1-start-the-web-app)
2. [The parts of a project](#2-the-parts-of-a-project)
3. [The pages](#3-the-pages)
4. [Choose your path](#4-choose-your-path)
5. [Procedure: a brownfield project](#5-procedure-a-brownfield-project)
6. [Procedure: a greenfield project](#6-procedure-a-greenfield-project)
7. [Task guides](#7-task-guides)
8. [The daily loop](#8-the-daily-loop)
9. [Troubleshooting](#9-troubleshooting)
10. [Quick reference](#10-quick-reference)

---

## 1. Start the web app

1. Open a terminal in the folder of your project.
2. Run `cdec ui`.

The browser opens `http://127.0.0.1:8765`. If the folder has a `cdec` project, the app opens
it at once. If the project has several codebases, the app opens the [overview](#310-the-overview).

If the folder has no project, the app asks: "Set up a cdec project in this folder?"

1. Select **Set up**.
2. Select **Add a folder…** and choose a folder with code. Do it again for each other folder.
3. Make sure that the language is correct.
4. Give the codebase a name, for example `backend`.
5. Select **Set up the project**.

`cdec` writes `.cdec/` in the folder where you started it. It does not change your code. To
look around first, select **Not now**. The app then stays on the home page, and it does not
ask again for this folder.

The home page has four ways to open something. Select **code-constraints** at the top left to go there.

| Choice | Use it when |
|---|---|
| **This folder** | You started `cdec ui` in your project. Select **Open the project** or **Set up this folder…**. |
| **Open a folder** | The code is in another folder. Type the path, or select **Browse…** and choose the folder. |
| **Recent folders** | You opened the folder before. Select the path, or one of its saved views. |
| **Open a model file** | You have a saved diagram (`.xmi` or `.json`) and no source code. |

The app finds the language of the code. If the language is wrong, change it in the
**Language** list before you open the folder. For an empty folder, choose the language of
the code that you plan to write.

A folder opens on its **Project** page. A saved view opens on its diagram.

> **NOTE:** If you work from a clone of `code-constraints`, the `cdec` on your path can be
> an older version. Then run `.venv/Scripts/python.exe -m code_constraints.cli ui`.

> **NOTE:** The app changes files only for requests from your own machine. A web page in
> another browser tab cannot change your rules or read your folders.

---

## 2. The parts of a project

A project in `cdec` has four parts. Each part has a page.

| Part | What it is | Page |
|---|---|---|
| **The codebase** | The folders with your source code, in one language. A project can have several codebases. | **Options** |
| **Class diagrams** | Models of the code. A model comes from the code (a snapshot), or you draw it (a target). | **Diagrams** |
| **Constraints and rules** | What the code must obey. A rule is in `.cdec/rules.yaml`. A constraint tag is in the source code. | **Rules** |
| **Check reports** | What the rules report on a model, against a baseline. | **Checks** |

Four more pages show the same parts from another side:

- **Project** is the overview: what the project has, one card for each kind of asset.
- **Library** lists every asset, and opens, renames and deletes it.
- **Timeline** shows how the code changed and where it goes: the snapshots on one line, and the
  plans that start from them.
- **Compare** shows what changed between two models.

### 2.1 Models

Every page names a model in the same way. There are five kinds:

| Model | What it is |
|---|---|
| **The code of today** | The source code as it is on the disk now. |
| **The target** | The reference model in `.cdec/reference.xmi`. It is "the goal" while a goal is open. |
| **A step of the timeline** | The model that the app saved at that step. |
| **A git revision** | The code at a branch, a tag or a commit. |
| **A file** | A model file (`.xmi` or `.json`) that you add. |

You can show any model, compare any two models, and check any model.

### 2.2 Words

| Word | Meaning |
|---|---|
| **Reference** | The saved model that the check compares the code with. |
| **Goal** | A reference that describes code that does not exist yet. It has a name and a reason. |
| **Checkpoint** | A saved step on the way to the goal. |
| **Rule** | One test in `.cdec/rules.yaml`. The check runs all rules. |
| **Constraint tag** | A mark on a class or a method in the source code, for example `sealed`. |
| **Issue** | A fault that a rule reports. Each issue has a key, for example `V-DD3EA5B2`. |
| **Exception** | An issue that you accepted, with a reason. The check no longer fails for it. |
| **Lock** | A frozen implementation. The check fails when the body changes. |
| **Shim** | A small file that makes the tags valid code. `cdec` copies it into the project. |

### 2.3 Files

Each codebase has its own folder in `.cdec/`, for example `.cdec/backend/`. The file
`.cdec/project.yaml` lists the codebases. This manual writes the paths in the short form: for
the codebase `backend`, read `.cdec/rules.yaml` as `.cdec/backend/rules.yaml`. An older project
with one codebase has the files directly in `.cdec/`, and it needs no change.

| File | Content | Who writes it |
|---|---|---|
| `.cdec/rules.yaml` (top part) | Settings and rules | You, and the Rules page |
| `.cdec/rules.yaml` (below the marker line) | Exceptions and lock digests | The tool |
| `.cdec/reference.xmi` | The reference model | The tool |
| `.cdec/history/` | One model and one note for each step of the timeline | The tool |
| `.cdec/walkthroughs/` | One file for each saved walkthrough | The tool, when you save one |
| `.cdec/snapshots/` | The snapshot collection: one model, its diagrams and one note for each snapshot | **Take a snapshot** |

Commit all of these files. They are the record of your decisions. The snapshot collection is
optional: to keep it on your machine only, add `snapshots/` to `.cdec/.gitignore`.

---

## 3. The pages

### 3.1 Project

The Project page is the overview of a project. The top line shows the language, the code
folders, the number of classes and the git branch. Select the language or a folder to change it
in the [options](#38-options). Below it, each card holds one kind of asset:

| Card | What it holds |
|---|---|
| **To review** | The proposals that wait for your decision. It shows only when there is one. |
| **Recent reviews** | The last walkthroughs that you answered, with your decision. Select one to read it again. |
| **Diagrams of the code** | One button for each diagram of the code of today. |
| **Snapshots** | The newest snapshots. Select one to see it alone. |
| **Plans and proposals** | How the code should become. |
| **Walkthroughs** | The explanations of an agent that somebody saved. |
| **Saved views** | The choices of classes and diagrams that the team shares. |
| **Rules** | The number of rules, locks and accepted issues, and the buttons to add a rule or a constraint. |
| **Reference** | The model that the check compares the code with, or the goal. |

**See all** opens the asset in the Library. **▸** next to a snapshot or a plan shows the diagrams
that it has. **New plan…** opens a copy of the code in edit mode. **Getting started** shows the
first steps, until you have done them.

#### Snapshots

Select **Take a snapshot** to parse the code and keep the UML model of this moment. The
snapshot records the time, the git branch, the commit, the rules in force and the locks. A
`+` after the commit means that the folder had uncommitted changes.

Each snapshot has a fingerprint: a hash of the model. Source lines, the canvas layout and the
time are not part of it. When the fingerprint, the rules and the locks are the same as in the
newest snapshot, the page tells you so and adds no snapshot. An older fingerprint gives a new
snapshot: the code went back to an older state, and the timeline shows the return.

Take a snapshot from the Project page, the Timeline, the Library or the tree of the Diagrams page.
To rename or delete one, use the pencil and the trash can in the Library, or right-click it in the
tree of the Diagrams page.

A snapshot is **outdated** when the project now has another language or other code folders. A
comparison with it shows every class as changed. The Project page then shows a message:
**Delete it…** removes these snapshots.

> **NOTE:** The app does not delete a snapshot that a saved walkthrough or a saved view shows. The
> message names it. Delete that asset first, in the Library.

After you change the source code, select **⟳** at the top of the window. The app reads the code again.

#### Proposals to review

When an agent runs `cdec propose`, the model goes to `.cdec/proposals/`. No viewer has to run.
When you open the project, the **Project** tab shows the number of proposals that wait. On the
other pages a notice shows at the top. While a project is open, a new proposal shows within
seconds.

1. Select **Review**, or select the proposal in **To review** on the Project page or in the Library.
2. The **Compare** page shows the proposal against the code. Green is still to build. To see the
   proposal alone, with its own diagrams, open it in the tree of the **Diagrams** page.
3. Select **Set as goal…** to make it the target, or **Dismiss** to set it aside.

**Dismiss** is also next to the proposal on the Project page. Use it for an old proposal that needs no
review any more. It does not change the goal.

Both decisions move the file to `.cdec/proposals/reviewed/`, so the file stays in the project. When an
agent proposes an accepted model again with no change, it does not wait again.

When the agent explains the proposal in a walkthrough, **Review** opens that walkthrough. You decide on
its last page.

#### Discuss diagrams with an agent

During a chat, an agent can open the browser on the parts of the project that you talk about. The agent
uses `cdec show` or the MCP tool `cdec_show`. The review fills the window, and it shows one step at a
time. The story is on the left: paragraphs, with the code that they talk about between them. The diagram is on
the right, and it stays in view while you read.

- A name of the code has one colour in the text, on the diagram and in the code.
- The diagram grows with the story. The classes that you know already keep their place. A class can show
  only the members that the text is about, with the number of the other ones.
- **planned** marks code that does not exist yet.
- The diagram starts with these elements in view. Drag the canvas or turn the wheel to look around.
- Drag a class, a package or a step of an activity to move it. It stays there while the review is open.
- **Reset the view** puts the boxes and the view back.
- A text in the code with a number, for example ①, uses the extract that has the same number.
- Select **⋯ N lines** to open hidden lines. Select the file name to open the file in your editor.

1. Read the step. Then select **Next**, or press **→**. **Back** and **←** go back, and the list at the top
   goes to each step.
2. To comment, write in the field at the bottom and press Enter (Shift + Enter starts a new line). To point
   at an element of the diagram, select it first. To point at the code, select a line number (Shift + click
   selects a range). A text that you did not add yet is added when you go on.
3. After the last step, the page **Your answer** shows your comments. Write there what you think of the whole.
4. If the walkthrough shows a proposal that waits, select one of these:
   - **Approve**: the proposal becomes the goal, and it waits no more.
   - **Not yet**: the proposal continues to wait, and the agent reads your comments.
   - **Dismiss**: you do not want the proposal. It waits no more.
5. Send the answer. If the agent does not continue, tell it in the chat to read your comments.

The Project page and the Library keep the last 20 answered walkthroughs in **Recent reviews**. They are
on this computer only. To share one with the team, save it as a document.

When the agent started the viewer, your answer also stops it, and you can close the tab. To keep
the walkthrough as a document, save it before you send, or ask the agent to save it. A viewer that you
started with `cdec ui` continues to run.

You can also answer in the chat only. When the agent shows a new version, the open tab refreshes and
your comments stay. If you edit a diagram at that time, a
notice shows and your draft stays.

To use all the tools on a diagram, select **Explore this diagram**. The diagram opens in a new tab, and
the review stays open in its own tab. In the new tab, **← Back to the walkthrough** at the top opens the
step again. The address of the review names the step (`review=1&step=2`), so a reload or a bookmark
opens that step. **Close** leaves the review, and **Review** at the top opens it again.

#### Keep a walkthrough, and open it later

When you are happy with the explanation, keep it as a document of the project:

1. Commit the code that the steps show.
2. On the last page of the review, select **Save as a document**, or ask the agent to save it.
3. Commit the files that the page names.

The document in `.cdec/walkthroughs/` keeps the text, the code that you saw and your comments,
with your git name and the commit. It does not copy a diagram. Each step names a full model, a
snapshot of the Timeline or a plan, and the classes to show of it. If the Timeline has no snapshot of
that code, the save adds one.

The code of the project changes later, and the document does not. The app does not delete a snapshot or
a plan that a walkthrough shows. It names the walkthrough. To delete the walkthrough, use the Library.

If you save before you commit the code, the page names the files that are different in the commit.
Commit them and select **save again**, so that the document names the commit that has this code.

**Library**, **Walkthroughs** lists the saved ones. The search field finds the ones about a
class, a file or a word. The card on the Project page shows the newest ones. Select one to open it. It has the same page as a review, with the date, the
author and the commit at the top. Above a diagram, **Open the full model** shows the same classes on the
Diagrams page, and **Compare with the code of today** shows what changed. Both open a new tab with a
link back to the step. The address names the walkthrough and the step (`walkthrough=<id>&step=2`).
**Close** goes back to the
project of today.

A walkthrough can name earlier ones. Select a name after **Builds on** to open that decision.
**Replaces** and "A later decision replaces this one" connect an old decision with the one that followed it.

### 3.2 Diagrams

The Diagrams page shows **one diagram of one model**. It never compares by itself. To see what
changed between two models, use [Compare](#36-compare).

The tree on the left has every model of the project. Under each model are the diagrams that it
has. Select a diagram to show it:

```
Code of today
  Class diagram
    Default view
    Billing and its ports
  Package diagram
  Spines
    Game.Tick
  Sequences
  Components
  Architecture
The reference model
SNAPSHOTS
  Before the billing split
    Class diagram
    …
PLANS
SAVED BEHAVIOUR
```

**The views of the class diagram.** Below each **Class diagram** are its views:

| View | What it is |
|---|---|
| **Default view** | Every class of the model. It is always the first one, and you cannot delete it. |
| **Unsaved view** | The classes that you chose with a filter, for example with **Isolate**. It appears when you hide a class. |
| A name | A view that you or a teammate saved. |

To save a view:

1. Show the classes that you want, and put them where you want them.
2. Select **Save view…** at the top right, and give the view a name.

The view goes to `.cdec/views/`. Commit the file, and the team has the view too. Each model of the
tree has the same views, so you can look at one view in the code of today, in a snapshot and in a
plan. A message tells you when the model does not have some of the classes.

When you change a view that is open, the line above the diagram says **changed**. Then select
**Save changes**, **Discard changes** or **Save as a new view…**. A change that you do not save stays
until you close the tab, and an orange dot marks the view in the tree. Right-click a view to rename it or
to delete it.

| Diagram | What it shows |
|---|---|
| **Class diagram**, **Package diagram** | The structure. |
| **Spines** | The steps of one function, with what it reads, writes and calls. |
| **Sequences**, **Activities** | The UML diagrams of the functions with the tag `spine`, and of the marked regions. Python and C# only. |
| **Components** | Which parts read, write and call which. Read it from left to right: see below. |
| **Architecture** | The services, the stores, the topics and the external systems. |

- The line above the diagram names the model, the diagram and the view, so you always know what you look at.
- Right-click a model, or select **⋯**, to rename it, to delete it, to compare it with the code of
  today, or to start a plan from it.
- A snapshot keeps its class diagram, its components, its architecture and the spines of the
  functions with the tag `spine`. cdec makes the other diagrams from its commit. When the snapshot
  had uncommitted changes, or it is outdated, only the recorded diagrams show.
- **Compare with…** above a spine, a component diagram or the architecture of the code of today
  marks what changed since an older version. **Save to view** keeps the diagram under **Saved
  behaviour** in the tree.

**How to read the components.** A component is to the right of the components that use it. A line
leaves a box on the right and enters a box on the left. The ports of a box tell what the line means:

| Port | Meaning |
|---|---|
| Socket on the right, ball on the left | One component calls the other. The ball has the names of the operations. |
| `creates`, `«create»`, dashed line | One component creates an object of the other. |
| Empty square | One component reads the state of the other. |
| Full square | One component writes or changes the state of the other. |
| Flag | One component sends an event, the other receives it. |
| Diamond | One component keeps a reference to the other. |

The legend is below the drawing. Select a box or a line to see the functions and the lines of code
behind it.

**Traits.** A class or a method can carry traits: `sealed`, `immutable`, `stateless`, `pure`,
`locked` and the other constraint tags. Each one is a coloured badge. A trait can come from a
tag in the code or from a `traits:` entry or a rule in `.cdec/rules.yaml`:

| Badge | Meaning |
|---|---|
| `immut` | The code declares it. |
| `immut ⚙` | `.cdec/rules.yaml` declares it. |
| `immut ⚙+` | The code and `.cdec/rules.yaml` both declare it, the same way. |
| Red badge | The code and `.cdec/rules.yaml` declare it with different options. |

Hold the pointer over a badge to see its options and where each declaration is. Select a red
badge to see the declarations side by side, with the file and the line, and the three choices:
change the tag in the code, change the entry in `.cdec/rules.yaml`, or delete one of them.
cdec does not choose for you, and `cdec check` fails with a `T-` issue until you fix it. The
**Legend** explains the marks. Sequence lifelines, the lists of functions and
the details of the components and the architecture show the same badges.

The class diagram has the same controls in **View** and in **Edit**: the side panel with the
search, the layers and the class tree, the **Explore** tools, the **Visibility**
card (with **Re-layout**), the **Inspector** and the keys. In edit mode, the nodes are editable, and a line drawn from
one class to another adds a relation.

The class diagram has three kinds of line, in UML notation. The **Legend** shows them, and a
walkthrough shows a key with the lines of its diagram:

| Line | Meaning |
|---|---|
| Solid and dark, with a hollow triangle at one end | The class inherits from the class (or the interface) at the triangle. |
| Solid and grey, with an arrow | A field of the class has the type at the arrow. |
| Dashed and grey, with an arrow | Only methods use the type at the arrow: a parameter, a return value or the body. |

To select more than one class, hold Shift and select the classes, or hold Shift and drag a box
around them. In edit mode, the right-click menus change the draft:

| Right-click on | Item | Result |
|---|---|---|
| The empty canvas | A kind: **Class**, **Interface**, **Abstract class**, **Enum**, **Struct**, **Record**, **Static class** | The class dialog opens. **Save** adds the class at that point. |
| A class | **New derived class…** | A class that inherits from it, in the same package, below it. An enum, a static class and a struct have no derived class. |
| A class, or the selection | **Set layer…** | Choose a layer of the draft, add a new layer, or select **No layer**. Each class gets the `layer` tag. |

A new layer is not in the rule `layer-dependencies`. Add it on the Rules page.

**Package and layer.** The package of a class is where the class is in the code: a folder, a
module or a namespace. The layer is a slice of the architecture, for example `domain`. One
layer can hold classes of many packages. In edit mode:

- The class dialog has a **Layer** field. Choose a layer, **— no layer —** or **＋ New layer…**.
- **Manage layers…** in the class dialog, **Manage…** in **Set layer…** and **manage** in the
  **Layers** list of the side panel open one dialog. It adds, renames and deletes the layers of
  the draft. A rename changes the tag of each class of the layer. A delete takes the tag away.
- A layer is a tag on its classes, so a new layer that no class has yet stays in the editor
  only. The dialog shows it as "not on a class yet".

**Sub-layers.** A dot in a layer name makes a sub-layer: `domain.billing` is in `domain`, and
`domain.billing.tax` is in `domain.billing`. The depth has no limit.

- In **Area** mode, a sub-layer is a frame inside the frame of its layer. Drag a frame to
  move it with each frame and class in it.
- The **Layers** list of the side panel is a tree. A check box or **only** acts on a layer
  and its sub-layers.
- In the layer dialog, **+ Sub-layer** starts the name of a new sub-layer. A rename or a
  delete of a layer also renames or deletes its sub-layers.
- The rule `layer-dependencies` uses the most specific row of its matrix for a class. A
  sub-layer with no row follows the row of its layer. See `docs/RULES_CATALOGUE.md`.

**Layers.** When a class has a `layer` tag, the side panel shows a **Layers** list:

- The check box shows or hides a layer. **only** shows one layer alone.
- **+ uses** shows a layer and the layers that its classes reference.
- **Group by: Layer** above the class tree lists the classes by layer, then by package. It also
  sets the groups of the canvas.

In the **Visibility** card, **Groups** chooses **Namespaces** or **Layers**, and **Draw as**
chooses **Node** (a box for each group) or **Area** (a frame around its classes). Select **?** to
read what a layer is, how cdec uses it, and why a design has layers.

**Reference lines.** In the **Visibility** card, select **Color & filter…** next to
**References**. The dialog holds groups of classes. Each group has a color and a direction:

- **Leaving** colors the references from the classes: their dependencies.
- **Entering** colors the references to the classes: the classes that use them.
- **Both** colors the two kinds.

Type in the search box of a group to find a class. Press Enter to add the first match, or use the
arrow keys. **+ Selection** adds the classes that are selected on the canvas. When a line is in two
groups, it gets the color of the first group. **Show only the reference lines of the groups** hides
the other reference lines. **Show only these classes** hides every class that is not in a group or
at the other end of a line of a group. The workspace view keeps the groups.

Select **Edit** to change the shown model. See [section 7.1](#71-plan-a-change).

### 3.3 Rules

The Rules page shows what the project demands. It has three tabs:

- **Rules**: each rule of `rules.yaml`. Change the severity, select **Change…** or **Remove**.
- **Constraints in the code**: each constraint tag, with the classes and methods that have it.
- **Locks**: each locked element, and the state of its digest.

### 3.4 Checks

The Checks page shows the report of the check. It has two lists and two tabs.

- **Check**: the model that the rules read.
- **against**: the baseline. The rules that look for a change compare with it.
- Tab **Report**: each rule, with its open issues.
- Tab **Accepted issues**: the list of exceptions.

The default run is the code of today against the reference. This is the run of `cdec check`.
You can accept an issue only in the default run.

### 3.5 Timeline

The Timeline page shows how the project came here and where it goes. The graph is at the top.
Below it are the details and the actions of the step that you select: its diagrams, its
comparisons and its next steps. **◀ Previous** and **Next ▶**, or the arrow keys, move along the
snapshots.

The graph has three parts:

- **The main line** holds the snapshots of the code, oldest first. The newest snapshot is
  the code of today. **Take a snapshot** adds a step. When git has a commit that the newest
  snapshot does not have, or the rules or the locks changed after it, the page tells you. Select
  **Take a snapshot** to put the commit on the line, or **Show the change** to see what changed.
- **The rules** and **the locks** are two thin lanes above the line. A square shows where the
  rules in force or the approved locks changed, for example `+1` or `−2`. The first square
  shows the count. Put the pointer on a square to read the names. Select it to select its
  snapshot: the caption lists what was added, removed and changed. A snapshot that is older
  than this feature did not record them, so the lanes start at the first snapshot that did.
- **The plans** are below the line. A plan is a proposal. A dotted line connects it to the
  snapshot that it starts from. Each revision of a plan is one row below the plan, with a
  blue line between the two.

Each step is a small circle. A snapshot has its name above the line, and a plan has its
name on the left. You cannot drag the steps.

| A plan | Meaning |
|---|---|
| Blue | Open. The code does not have the plan yet. |
| Blue ring | Revised. A newer revision is below it. |
| Green, with a solid line to a snapshot | Reached. The code has the plan from that snapshot on. |
| Red | Locked. `cdec check` fails until the code matches the plan. |
| Grey ring | Dismissed in the review. |

Select a step to see its details:

- **Its diagrams** opens the step alone, on the Diagrams page.
- **Compare** has one button for each useful comparison. For a snapshot: the change since the
  snapshot before, and the change in the code since then. For a plan: what the plan changes, and
  what the code must still build. A button opens the Compare page.
- **Rename** and **Delete** are at the right of the name.

Right-click a step for all of its actions. The context-menu key of the keyboard also opens the menu.

**Start the timeline here** sets the epoch: the older snapshots do not show, and they stay in
`.cdec/snapshots/`. Select **Show them here** to start the line at the oldest snapshot again.

**Go back to here…** deletes the snapshots after it. Use it after a roll-back of
the code. A plan that starts or ends in a deleted snapshot goes back to the line. As an
option, the snapshot also becomes the reference. cdec does not change the code: roll the
code back with git.

**Restart the timeline…** clears the timeline. It deletes every snapshot and, as an option, every plan and
the decision log. A snapshot of the code of today then starts the new timeline. The
reference, the rules and the accepted issues stay.

**New plan from here…** and **Revise the plan…** open the model in edit mode on the
Diagrams page. **Save as plan** adds a new plan that starts from the snapshot. **Save the
plan** adds a revision below the plan that you edit. A revised plan that waits for a review
is filed as `revised`. When you revise the locked plan, the lock and the goal move to the
revision.

The details of a plan have **Starts from** and **Reached in**. Use them to move the ends of
the plan to other snapshots. When the snapshot that a plan starts from is deleted, the
plan starts from the newest snapshot before it.

**Decision log** opens the entries of `.cdec/history/` in the Library: each goal, checkpoint and
rule change, with the rules that were on. **Agent hook** opens the switch of the Stop hook of the
coding agent. See [7.10](#710-lock-a-plan-for-the-coding-agent).

### 3.6 Compare

The Compare page shows what changed between two models. The bar at the top has two lists:

- **Original**: the earlier state.
- **New**: the later state.

cdec puts the later state in **New**: a proposal or a goal comes after the code, and the code
comes after a snapshot. Select **⇄** to exchange the two models. **Add a model file…** adds a file
to both lists.

Three buttons change the canvas at once:

| Button | The canvas shows |
|---|---|
| **Original** | The original model only |
| **Changes** | The new model, with the differences in colour |
| **New** | The new model only: the end result |

| Colour in **Changes** | Meaning |
|---|---|
| Green | Added in the new model. |
| Red | Removed from the original model. |
| Yellow | Both have it, with different members. |

Examples:

| To see | Original | New |
|---|---|---|
| What is still to build | The code of today | The goal |
| What the code gained since the start | The first snapshot | The code of today |
| What a branch changes | git: main | The code of today |
| What changed between two snapshots | The older snapshot | The newer snapshot |

### 3.7 Library

The Library lists every asset of the project. The list on the left has one entry for each kind:

| Section | What it holds |
|---|---|
| **To review** | The proposals that wait for a decision. |
| **Recent reviews** | The last walkthroughs that you answered. |
| **Snapshots** | Every snapshot, also the ones before the start of the timeline. |
| **Plans and proposals** | The target models of an agent or a person. |
| **Walkthroughs** | The saved explanations. |
| **Saved views** | The views of `.cdec/views/`. |
| **Model files** | The other `.xmi` and `.json` models in `.cdec/`. |
| **Decision log** | The goals, the checkpoints and the rule changes. |

- Select the name of an asset to open it. **▸** shows the diagrams that it has.
- The pencil renames an asset, and the trash can deletes it.
- To delete several snapshots, select their check boxes. **Select the N outdated** selects the ones
  that do not fit the language or the code folders of today.
- The search field also finds the words in a walkthrough.

### 3.8 Options

The Options page has everything that configures the project. The list on the left is a tree: each
codebase, with its parts below it, and then the settings of the whole project.

| Part of a codebase | What it sets |
|---|---|
| **Language** | The language of the code. |
| **Code folders** | The only folders that cdec analyzes. |
| **Analysis engine** | The Python engines, or the compiled Odin port. |
| **Reference** | The model that the check compares the code with. |

| Settings of the project | What it has |
|---|---|
| **Automatic checks** | The hook of the coding agent, and the setup for CI and pre-commit. |
| **Data and files** | Read the code again, download the XMI, and fold in the files of an older `cdec`. |

#### Language

A codebase has one language. If it is wrong, the project shows no classes. When the files look like
another language, the Project page and the options show a button, for example **Change to
TypeScript**. One click changes the `language:` setting of `rules.yaml` and reads the code again.
You can also choose the language from the list.

#### Code folders

The `.cdec/` folder can be at the root of the project while the code is in one or more
sub-folders. For example, `.cdec/` is in `project`, and the code is in `project/src/code` and
`project/Editor/src`.

1. Open **Options**, and find **Code folders**.
2. Select **Change…**.
3. Select **Add a folder…**, open a folder that holds code, and select **Use this folder**.
4. Do step 3 again for each other folder. To take a folder out of the list, select **Remove**.
5. Select **Save the folders**.

cdec then analyzes only these folders. In the example, it ignores `project/Editor/misc` and
`project/misc`. The app writes the `source:` setting of `rules.yaml`.

Package names start at each folder. Choose the folder that your imports start from. After a
change, select **Accept the code as the reference…**, so the reference has the same names. The old
snapshots become [outdated](#snapshots).

> **NOTE:** If two folders have a package of the same name, the model shows one package with
> the classes of both. If the two packages are not related, make two codebases.

Four steps read the code. **The folders of each step** shows the folders that each step reads
now, and whether they are the code folders or folders of its own. Give a step its own folders
only when that step must see less code or other code. For example, the check covers one service of a
monorepo, and the diagrams show every service.

| Step | What it does with its folders |
|---|---|
| **Diagrams** | Shows the diagrams of the code of today. **Open in editor** and **Reveal** find the files here. |
| **Snapshots** | Parses the code for **Take a snapshot**, the checkpoints, and **Accept the code as the reference**. |
| **Plans** | Gives the code that a plan or a proposal is compared with. Green is what this code must still build. |
| **Check** | Gives the code that `cdec check` and the Checks page analyze: the rules, the tags and the locks. |

Select **Change…** to give a step its own folders, and **Reset** to go back to the code folders.
The app writes the `scopes:` setting of `rules.yaml`.

Class names come from the folders. If **Check** and **Snapshots** read different folders, the
check can report every class as changed. The page shows a warning in that case.

#### Several codebases

A project can hold several codebases, for example a backend in Python and a frontend in
Svelte, or one for each service. Each codebase has its own language, code folders, rules,
reference, accepted issues, locks and timeline.

1. Open **Options**. In the list on the left, select **+ Add a codebase…**.
2. Choose the folders with its code, the language and a name.
3. If the project has one codebase with no name, give that codebase a name too. Its files move
   to their own folder in `.cdec/`. Its rules, accepted issues, locks and history stay the same.
4. Select **Add the codebase**.

The app opens the new codebase. A list at the top of the window shows the codebase that the
pages show. Choose another codebase in this list to see the same page for it. Select **All
codebases…** to open the [overview](#310-the-overview).

### 3.9 Wizards

A wizard is a short dialog with steps. Use **Back** and **Next** to move between them.
**A wizard writes nothing before its last step.** If you close it early, nothing changes.

| Wizard | Task |
|---|---|
| **Add a rule** / **Change a rule** | Choose a rule, fill in a form, see what it reports, turn it on. |
| **Put a constraint on a class** | Choose a class and a tag. Get the line to paste. Confirm the tag. |
| **Accept the code as the reference** | Make the code of today the new reference. |
| **Run the check automatically** | Get the setup for CI, pre-commit and coding agents. |

`cdec` never edits your source code. When a task needs a change in the code, the wizard
gives you the exact text to paste.

### 3.10 The overview

The overview is the first page of a project with several codebases. It has one row for each
codebase: the language, the code folders, the number of classes and the result of the check.
The app checks one codebase after the other, so the results come in one at a time.

- Select the name of a codebase or **Open** to go to its Project page.
- Select **Open the check** to see its report.
- Select **Add a codebase…** to add one.

---

## 4. Choose your path

| Your project | Path | First goal |
|---|---|---|
| The code exists. Nobody designed it, or the design drifted. | **Brownfield** | Record the code as it is. Turn on rules one at a time. |
| The folder has little or no code. You design first. | **Greenfield** | Draw the target model. Let the rules keep the code in the plan. |

A project can change path. A brownfield project that plans a big refactor uses the
greenfield steps for that refactor: it draws a target and sets it as the goal.

Both paths use the same four ideas:

1. **Record** the start. The app does this when it creates the project config.
2. **Plan** the target. The target is the goal.
3. **Protect** the plan. Rules fail the check when the code leaves the plan.
4. **Review** the journey. The timeline shows each step on the diagram.

---

## 5. Procedure: a brownfield project

**Goal:** adopt `cdec` on code that exists, with no wall of errors.

**Principle:** record first, enforce later. At each step the check passes. Only new faults fail.

### Step 1. Open the folder and create the project config

1. Run `cdec ui` in the folder of the project. The app asks to set up the project.
2. Select **Set up**.
3. Add the folders with the code, and give the codebase a name.
4. In **Start**, choose **Adopt the code that exists**.
5. Select **Set up the project**.

The app writes three things:

- `.cdec/rules.yaml` with no rule on
- `.cdec/reference.xmi`, a snapshot of the code of today
- The first step of the timeline, **Start**

The check passes now, because no rule is on.

### Step 2. Look at the code

1. Open the **Diagrams** page.
2. Find the classes that surprise you. Use the search box, the package tree and the **Explore** tools.
3. Select a class to see its details.

Write down the problems that you want to stop. Examples: the domain layer calls the web
layer, two packages depend on each other, one class refers to 30 other classes.

### Step 3. Turn on the first rule

Start with one rule. Choose a rule that protects a boundary that the code already respects.

1. On the Project page, select **Add a rule…**.
2. Choose a rule from the gallery.
3. Fill in the form. The name fields suggest the classes and the packages of your project.
4. Select **Try it**. The wizard runs the rule on the code of today. It writes nothing.
5. Read the result.
   - **0 issues:** the rule is safe to turn on.
   - **Some issues:** choose **Accept these**, or choose **Let them fail**.
6. Select **Turn on the rule**.

**Accept these** puts the issues of today into the list of exceptions. The check still
passes. Any new issue of the same rule fails. The list of exceptions is the work that is left.

The timeline gets a **Rules** step for the new rule.

### Step 4. Read the report

1. Open the **Checks** page.
2. Read the tab **Report**. Each rule shows its open issues.
3. If an issue is a real fault, fix the code. Then select **Check again**.
4. If an issue is a deliberate choice, accept it with a reason (see [section 7.4](#74-accept-an-issue)).

### Step 5. Add more rules, one at a time

Repeat step 3 and step 4. A good order:

| Week | Add | Why |
|---|---|---|
| 1 | One rule with the severity `warning`. | You collect data. Nothing fails. |
| 2 | Dependency rules, for example `forbidden-package-references` and `no-cyclic-package-dependencies`. | The most common drift. |
| 3 | Tags (`sealed`, `immutable`, `factory`) on the classes that matter, plus `tag-conformance`. | Protects the design inside the classes. |
| 4 | Locks on the few bodies that must not change, plus `implementation-locks`. | Freezes the most important code. |
| Later | `reference-architecture`. | Every structural change becomes a decision. |

If a new rule reports too many issues, do not remove it. Set its severity to `warning` on
the Rules page. Then decrease the number of issues with time.

### Step 6. Plan the refactor

1. On the Project page, select **New plan…**. The Diagrams page opens in edit mode.
2. Change the model until it shows the structure that you want.
3. Select **Set as goal…**.
4. Enter a name and a reason. The dialog counts the classes that the goal adds, removes and changes.
5. Select **Set as goal**.

The reference is now the goal. The timeline gets a **Goal** step. The source code does not change.

### Step 7. Work toward the goal and record progress

1. Change the code.
2. Select **⟳** at the top of the window.
3. On the Project page, in **Reference**, select **Compare it with the code**.
4. Read the diagram. Green is still to build. Red is in the code and not in the plan.
5. After each piece of work, select **Take a snapshot**. Give it a name that says what is done.
   To write a checkpoint in the decision log, run `cdec history add "TITLE"`.

Each checkpoint shows the distance to the goal: the classes to build, to change, and not in the plan.

### Step 8. Close the goal

When the code matches the goal:

1. On the Project page, find **Reference**.
2. Select **Accept the code as the reference…**.
3. Read the list of classes that join, leave and change.
4. Select **Next**. Enter a name and a reason, for example "Billing split is complete".
5. Select **Make the code the reference**.

The reference is now a snapshot of the code. The goal is closed. The timeline keeps the whole story.

### Step 9. Run the check on every change

In **Options**, **Automatic checks**, select **Set up the automatic check…**. See [section 7.9](#79-run-the-check-automatically).

---

## 6. Procedure: a greenfield project

**Goal:** design the architecture first. Then use rules to keep the code in the plan while it grows.

**Principle:** the model is the plan. The reference is the plan in a file. The rules enforce the plan.

### Step 1. Open the folder and create the project config

1. Run `cdec ui` in the folder of the project. The app asks to set up the project. An empty
   folder is correct.
2. Select **Set up**.
3. Add the folder where the code will be. Choose the language, and give the codebase a name.
4. In **Start**, choose **Start a new design**.
5. Select **Set up the project**.

### Step 2. Draw the target model

1. On the Project page, select **New plan…**. The Diagrams page opens in edit mode.
2. Add a class: select **+ Add class**. Enter the name and the package.
3. Double-click a class to edit it. Add attributes, operations and base classes.
4. Hover over a class and select **+ attribute** or **+ method** for a quick change.
5. To remove a class, select it and press **Delete**.

The JSON panel at the side shows the same model as text. You can type there. The diagram follows.

Add the constraints to the model at the same time. A class can carry tags: `sealed`,
`immutable`, `stateless`, `no-instantiation`, `factory`, `layer`, `locked`. The tags show as badges on
the diagram.

### Step 3. Set the goal

1. In edit mode, select **Set as goal…**.
2. Enter a name, for example "Order and billing core".
3. Enter the reason. Write why you chose this design. The reason is part of the record.
4. Select **Set as goal**.

Because the code does not exist yet, the whole model is green. The diagram is now a build list.

### Step 4. Check the plan

You can check the plan before you write code.

1. Turn on the rules of step 5 first.
2. Open the **Checks** page.
3. In **Check**, select the goal.
4. Read the report. A plan that breaks a layer rule or has a package cycle shows here.

The rules that read source code do not run on a model. The page lists them as "did not run".

### Step 5. Turn on the rules that keep the code in the plan

1. On the Project page, select **Add a rule…**.
2. Turn on these rules, in this order:

   | Rule | What it protects |
   |---|---|
   | `reference-architecture` | The code must match the goal. A class that is not in the plan fails. |
   | `forbidden-package-references` or `layer-dependencies` | The direction of the dependencies. |
   | `no-cyclic-package-dependencies` | No loops between packages. |
   | `tag-conformance` | The bodies obey the tags, for example `sealed`. |

3. At each rule, select **Try it**. In a new project, the rule reports few issues.

### Step 6. Build

1. Write the code. Use the green classes on the diagram as the list of work.
2. Put the constraint tags in the code (see [section 7.3](#73-put-a-constraint-on-a-class)).
3. Select **⟳**, then open the **Checks** page.
4. On the Project page, in **Reference**, select **Compare it with the code**. Green is what is still to build.
5. After each piece of work, select **Take a snapshot**.

When the check fails, there are two cases:

- **The code is wrong.** Fix the code.
- **The plan is wrong.** Change the plan (step 7). Do not accept the issue.

### Step 7. Change the plan

A plan changes while you build. Open the reference model in the tree of the **Diagrams**
page, and select **Edit**. Your earlier plan stays, and you add to it.
Then select **Set as goal…** and give the new goal a name and a reason.

The timeline keeps both goals. You can compare them on the Compare page.

### Step 8. Close the goal

When all classes are built, do [section 5, step 8](#step-8-close-the-goal). Then plan
the next goal.

### Step 9. Run the check on every change

See [section 7.9](#79-run-the-check-automatically).

---

## 7. Task guides

### 7.1 Plan a change

1. On the Project page, select **New plan…**.
2. Change the model.
3. Select **Set as goal…**. Enter a name and a reason.

To start the plan from another model, right-click it in the tree of the **Diagrams** page and select
**New plan from here…**.

**Save as plan** keeps the model as a plan of the timeline, and does not change the goal.

### 7.2 Add, change or remove a rule

To add a rule:

1. On the Project page or the Rules page, select **Add a rule…**.
2. Choose a rule. Fill in the form.
3. Select **Try it**. Read the issues.
4. Select **Turn on the rule**.

Use **Edit as text** if the rule has an option that the form does not show.

To change a rule:

1. Open the **Rules** page. Select the rule to open it.
2. Select **Change…**, or select **Remove**. The app asks you to confirm a removal.
3. To change only the severity, use the list on the row of the rule.

| Severity | Effect |
|---|---|
| `error` | The check fails. |
| `warning` | The check reports the issue and passes. |
| `off` | The rule does not run. |

Two limits:

- A change removes the comments inside that rule entry. Comments before the entry stay.
- If your rules are in `.cdec/rules/*.yaml`, the app shows them but cannot write them.
  Change the file by hand. The tool never writes into `.cdec/rules/`.

### 7.3 Put a constraint on a class

1. On the Project page or the Rules page, select **Put a constraint on a class…**.
2. Search for the class or the method. Select it, then select **Next**.
3. Choose the tag, for example `sealed`. Select **Next**.
4. Select **Copy the shim file into the project**. This makes the tag valid code.
5. Copy the import line and the tag line. Paste them into your source file. The wizard can open the file.
6. Select **I wrote the tag**. The wizard parses the code again.
   If the wizard does not see the tag, it stays on the step and tells you why.
7. If the rule that checks the tag is not on, turn it on in the last step.

The tab **Constraints in the code** of the Rules page lists every tag in the project.

To give a constraint without changing the code, add a `traits:` entry to `.cdec/rules.yaml`
instead, for example `- classes: ["app.domain.*"]` and `immutable: true`. One entry can cover
a whole package. The diagram marks those badges with `⚙`. See
[Traits in rules.yaml](RULES_CATALOGUE.md#traits-in-rulesyaml).

### 7.4 Accept an issue

Accept an issue only when the code is correct and the rule is too strict for this one case.

1. Open the **Checks** page. Make sure that the run is the code against the reference.
2. Find the issue. Each issue has a key.
3. Select **Accept…**. Enter the reason.

The issue moves to the tab **Accepted issues**. The reason stays in `rules.yaml` for the
next reviewer.

To accept all open issues of a rule, select **Accept all N…** on the rule. Use this only
to adopt a rule on old code.

A lock issue is different. You cannot accept it as an exception (see [section 7.7](#77-lock-an-implementation)).

### 7.5 Withdraw an accepted issue, and clean the list

1. Open the **Checks** page. Select the tab **Accepted issues**.
2. Select **Withdraw** on an entry. The issue fails the check again.
3. Select **Remove the N stale entries**. This removes the exceptions whose issue no longer occurs.

A short list of exceptions is a sign of a healthy project.

### 7.6 Check against another model

The Checks page can run the rules with other inputs. These runs change nothing.

| To learn | Check | against |
|---|---|---|
| What `cdec check` reports | The code of today | The reference |
| What a branch adds, compared with `main` | The code of today | git: main |
| What changed since an older snapshot | The code of today | A step of the timeline, or a file |
| If the plan obeys the rules | The goal | The reference |
| If an older state obeyed the rules of today | A step of the timeline | The reference |

To use a model file here, first add it on the Compare page with **Add a model file…**.

Select **Back to the code against the reference** to return to the default run.

### 7.7 Lock an implementation

A lock freezes the body of a class or a function. The check fails when the body changes.
Use locks for code that must not change by accident, for example a tax calculation.

1. Open the **Rules** page. Select the tab **Locks**.
2. Select **Lock an element…**. The tag wizard gives the `locked` tag to paste.
3. If the lock rule is not on, select **Turn on the lock rule…**.
4. Select **Record the N new locks**. The app saves the digest of each locked body.

When a locked body changes, the tab shows "the body changed".

- If the change is a mistake, undo it. Then select **Check again**.
- If the change is approved, select **Accept this change…** on that one element.
  The app accepts one named element at a time. It never accepts all changes at once.

> **CAUTION:** Protect `.cdec/rules.yaml` with CODEOWNERS. The `locks:` section is the
> record of approved changes. A review of that diff is the control.

### 7.8 Use the timeline

1. Open the **Timeline** page. Select a snapshot or a plan, or use the arrow keys.
2. To see it, select one of **Its diagrams**. To see what changed, select a button of **Compare**.
3. To keep the state of the code, select **Take a snapshot**.
4. To remove a wrong snapshot, select **Delete**. The Library deletes several at once.
5. To give a snapshot a better name, select **Rename**.
6. To start the line at a later snapshot, right-click it and select **Start the timeline here**.
7. After a roll-back of the code, select the snapshot of that state and select **Go back to
   here…**. Or select **Take a snapshot**: the return shows as a new step.
8. To start again from nothing, select **Restart the timeline…**.

To add a plan, select a snapshot and select **New plan from here…**. Edit the diagram, then select
**Save as plan**. To change a plan, select it and select **Revise the plan…**, **Rename** or
**Delete**. Each save of a revision adds a step below the plan.

### 7.9 Run the check automatically

1. In **Options**, **Automatic checks**, select **Set up the automatic check…**.
2. Choose where the check runs:
   - **GitHub Actions** or **GitLab CI**: copy the text into your workflow file.
   - **Pre-commit**: copy the text into `.pre-commit-config.yaml`.
   - **A script**: select **Write the two scripts**. The app writes `cdec-ci.sh` and `cdec-ci.bat`.
3. Select **Next**. Read the setup for coding agents. Copy the commands and run them in a terminal.
   The app does not run them.

This is the one task that needs the command line: CI runs `cdec check`, not the web app.
The exit code is not zero when an issue is open.

### 7.10 Lock a plan for the coding agent

A locked plan is a target that the coding agent must build. Use it when an agent does a
refactor.

1. Make the plan: draw it on the Diagrams page, or let the agent send it with `cdec propose`.
2. Open the **Timeline** page. Select the plan, then select **Lock the plan…**.
3. Read the card, then select **Lock the plan**. The app does these steps:
   1. It makes the plan the goal (`.cdec/reference.xmi`). A waiting plan is accepted.
   2. It adds the rule `locked-plan` to `.cdec/rules.yaml`. `cdec check` then fails until
      the code has each class, base, attribute and method of the plan, and no class that
      the plan does not have. The code can have more members than the plan.
   3. With **Put the agent hook in place**, it adds a Stop hook to
      `.claude/settings.local.json`. Claude Code then runs `cdec check` before it ends a turn.
      While the check fails, the agent gets the report and continues.
4. Give the agent the task. The agent cannot end a turn while `cdec check` fails.
5. When the work is done, select **Take a snapshot**. If the snapshot matches the plan, the
   plan joins the line at that snapshot, and the app removes the rule `locked-plan`.

One plan is locked at a time. A lock on a second plan unlocks the first.

> **NOTE:** The hook runs every rule, not only the plan. An issue that needs a decision of
> a person (an exception, a rule change) also holds the agent. When one more attempt gives
> the same report, the hook lets the agent stop and ask you.

> **NOTE:** **Unlock the plan** removes the rule `locked-plan`. The plan stays the goal, and
> the hook stays on. Turn the hook off with the **Agent hook** switch in **Options**,
> **Automatic checks**, or on the **Checks** page.

The hook file is the local settings file of Claude Code. Do not commit it: the command in
the file names the Python of your cdec install, so a different `cdec` on `PATH` does not run.

### 7.11 Open or save a model file

To save the model of the code, open **Options**, **Data and files**, and select **Download the XMI**.

To open a model file with no source code:

1. Go to the home page: select **code-constraints** at the top left.
2. In **Open a model file**, choose the file.
3. To compare two files, choose the second file in **Compare with**.
4. Select **Open the file**.

To compare a file with the code, open the folder. Then use **Add a model file…** on the
Compare page.

### 7.12 Move from an older `cdec`

Older versions kept settings in `config.yaml`, `baseline.yaml` and `locks.yaml`. **Options**,
**Data and files** lists these files when it finds them. Select **Fold them in**. The app
moves their content into `rules.yaml` and deletes them.

---

## 8. The daily loop

| When | Do this |
|---|---|
| Before you code | On the Project page, in **Reference**, select **Compare it with the code**. Find the next green class. |
| While you code | Select **⟳**. Open the **Checks** page. |
| After a piece of work | Select **Take a snapshot** on the Project page. |
| When a rule blocks a good change | Decide: fix the code, change the plan, or accept the issue with a reason. |
| In a pull request | Review the diff of `.cdec/`. Exceptions, locks and goals are the decisions to review. |
| When the goal is complete | **Accept the code as the reference**. Then plan the next goal. |

The three answers to a failed check:

| The problem | The answer | The record |
|---|---|---|
| The code is wrong. | Fix the code. | The commit. |
| The rule is too strict for this one case. | Accept the issue with a reason. | An exception in `rules.yaml`. |
| The plan is wrong. | Edit the model. Set a new goal. | A **Goal** step in the timeline. |

---

## 9. Troubleshooting

| Problem | Cause | Action |
|---|---|---|
| The home page has no **This folder** card. | You opened the app from another machine. | Open the app at `127.0.0.1` on the machine that runs `cdec ui`. |
| The app does not ask to set up the project. | You selected **Not now** before. | On the home page, select **Set up this folder…**. |
| The app opens a project, and you want another folder. | `cdec ui` opens the project of the folder where you start it. | Select **code-constraints** at the top left, then **Open a folder**. |
| A class is missing from the diagram, and the tree does not show **Default view** as the open view. | A saved or an unsaved view shows only some classes. | Select **Default view** in the tree. |
| A class is missing from the default view. | Its file is not in the code folders. | Add the folder in **Options**, **Code folders**. |
| The project shows no classes. | The language or the code folders are wrong. | Select **Change to …** in the message, or open **Options**. |
| A comparison shows every class as changed. | The snapshot is outdated: it is of another language or other code folders. | Delete it in the Library, and take a new one. |
| The app does not delete a snapshot. | A saved walkthrough or a saved view shows it. | Delete the one that the message names first, in the Library. |
| A snapshot has fewer diagrams than the code. | It had uncommitted changes, so cdec cannot make the others from its commit. | Commit first, then take a snapshot. |
| There is no sequence diagram. | The language is not Python or C#, or no function has the tag `spine`. | Put the tag `spine` on the function. |
| The app reports an error in `.cdec/project.yaml`. | The file lists a codebase that has no folder. | Correct the list, or put the folder back. |
| The app does not show a new feature, or a diagram looks as before an update. | A viewer from before the update still runs. An agent can start one with no terminal. | Do what the message at the top of the page says: stop that process, then run `cdec ui`. |
| The browser does not open a page. | Another program uses port 8765. | Run `cdec ui --port 8790`. |
| The diagram does not show a change in the code. | The app shows the last parse. | Select **⟳** at the top. |
| A new rule reports many issues. | The code already breaks the rule. | Select **Try it**, then **Accept these**. Or set the severity to `warning`. |
| The Rules page cannot change a rule. | The rules are in `.cdec/rules/`. | Change the file by hand. |
| A rule shows "did not run". | The rule needs source code and the checked model has none. Or the rule needs a reference. | Check the code of today. Read the reason on the row. |
| There is no **Accept…** button. | The run is not the code against the reference. | Select **Back to the code against the reference**. |
| The tag wizard does not see the tag. | The import line is missing, or the tag is not next to the class. | Make sure that the import line is in the file. Remove empty lines between the tag and the class. |
| A lock fails after a small edit. | The body changed. A comment change does not count. A code change does. | Undo the change, or accept it for that one element. |
| The lists have no git revision. | The folder is not in a git repository. | Use the steps of the timeline, or a model file. |
| "This diagram is a comparison of two models." | You set a comparison as the reference. | Open the model alone, on the Diagrams page. |

---

## 10. Quick reference

### Where each task is

| Task | Page |
|---|---|
| Open a folder, a recent project or a model file | Home |
| Set up a project | The question at the start, or Home, **Set up this folder…** |
| Add a codebase | Options or the overview, **Add a codebase…** |
| Go to another codebase | The list at the top of the window |
| See the check of every codebase | The list at the top, **All codebases…** |
| Find the next step, start any task | Project |
| See what the project has | Project |
| Find, rename or delete an asset | Library |
| Review a proposal of an agent | The notice at the top, or Project |
| Change the language | Options, **Language** |
| Choose the folders with the code | Options, **Code folders** |
| See the code as a diagram | Diagrams, **Code of today** |
| See every class again | Diagrams, **Default view** |
| Keep the classes that show now | Diagrams, **Save view…** |
| See a snapshot or a plan alone | Diagrams, the tree |
| See a spine, a sequence, the components or the architecture | Diagrams, the tree |
| Compare two models | Compare |
| Find a walkthrough or a proposal | Library |
| Draw or change the target | Diagrams, **Edit**, **Set as goal…** |
| Add a rule | Project or Rules, **Add a rule** |
| Change or remove a rule | Rules, tab **Rules** |
| See and add constraint tags | Rules, tab **Constraints in the code** |
| Record or accept locks | Rules, tab **Locks** |
| See why the check fails | Checks, tab **Report** |
| Check a plan, or check against a snapshot | Checks, **Check** and **against** |
| Accept an issue | Checks, tab **Report** |
| Withdraw an accepted issue | Checks, tab **Accepted issues** |
| See the journey of the project | Timeline |
| Record progress | Project or Timeline, **Take a snapshot** |
| Set where the timeline starts | Timeline, right-click a snapshot, **Start the timeline here** |
| Go back after a roll-back of the code | Timeline, the snapshot, **Go back to here…** |
| Clear the timeline | Timeline, **Restart the timeline…** |
| Add, edit, rename or delete a plan | Timeline, the snapshot or the plan |
| Make the coding agent build a plan | Timeline, the plan, **Lock the plan…** |
| Turn the agent hook on or off | Options, **Automatic checks**, or Checks |
| Close a goal | Project, **Accept the code as the reference…** |
| Set up CI and coding agents | Options, **Automatic checks** |

The [CLI reference](CLI_REFERENCE.md), section 2.6, gives the command behind each task.

### Not in the web app

- A change of the source code. `cdec` gives you the text to paste.
- The check in CI. CI runs `cdec check`.
- The update of `cdec` itself (`cdec update`).
- The bypass for locks (`--bypass-locks`). Use it only in an emergency, from the command line.
- A check with only some of the rule files (`cdec check --rules-file`).
