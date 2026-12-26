---
description: Writes a walkthrough of a design or of a change with `cdec show`. The text explains the whole story step by step, with blocks of real code between the paragraphs and a diagram next to them that grows with the story. A map of components shows how the design fits in the architecture. Each class, method and field has its exact name in backticks, and the name has the same colour in the text, on the diagram and in the code. Use when you explain a proposal or a refactor, when a reader must understand what changes, what goes away and what replaces it, when you show how code works, or when you trace a call through the files. Also use it to save an explanation as a document of the project, and to find the earlier decisions about a class.
---

# Walk a person through a design

A walkthrough explains one subject as a whole. The reader goes through it with **Next**, and at
the end the reader knows how the design works and why it is that way.

A step has two sides:

- **The story, on the left.** Paragraphs and blocks of code, in the order that you write them.
- **The diagram, on the right.** It stays in view while the reader reads the story.

The page has no other tools. The reader can write a comment at each step. The last page asks for
the answer to the whole walkthrough. When the steps show a proposal that waits, the reader also
selects **Approve**, **Not yet** or **Dismiss** there. The reader does not approve single steps, so
do not ask for it.

Use a walkthrough:

- After you write a proposal, so that the reviewer can understand it and judge it.
- When a reviewer asks why, and the answer needs more than one sentence.
- To show how existing code works before you propose a change.
- To explain a finished design to developers who join later. Save it, as below.

For a single question, show one step, or ask in the chat.

## Write for a reader who does not know this code

You read the files before you wrote the plan. The reader did not, and does not know your
reasons. A text that is clear to you can thus be empty for the reader. Obey these six rules.

### 1. Give the context first

Before the first change, say what the code does today. Say who calls it, when it runs, and which
data it holds. Show the code that does it. Explain each class when it comes into the story for the
first time: what it is for, in one sentence.

Do not use a word of your plan before you explain it. "The handlers become states" says nothing to
a reader who does not know what a handler is here.

### 2. Use the exact names

Write each class, method, field, file and event as the code writes it, in backticks.

| Wrong | Correct |
| --- | --- |
| The chase handler decides when to stop. | `ChaseHandler.Tick` decides when to stop. |
| The machine keeps the timer. | `NpcFsm` keeps the timer in `_pauseRoll`. |
| We add a policy for prices. | `PricingPolicy` is new. It holds the price rules. |

A reader cannot know that "the chase handler" is the class `ChaseHandler`. Use the name each time,
also when you used it in the sentence before. Do not use two words for one thing.

The name in backticks is also the link. A name that you put in `highlight` or in a `mark` gets one
colour in the text, on the diagram and in the code. Thus:

- Name in the text each thing that you highlight or mark.
- Highlight or mark each thing that the paragraph is about.
- Use 5 colours or fewer in one step. With more, the reader cannot follow them.

### 3. Explain each thing that goes away

The diagram shows a removed member in red. The reader then asks three questions, and the same step
must answer them:

1. **What did it do?** Show the old code.
2. **Why does it go?** Name the problem that it causes, or the part that makes it unnecessary.
3. **What does its work now?** Name the new class or method, and show the planned code. If nothing
   does that work now, say it, and say why that is safe.

Do the same for a new class: say what it is for, and who creates it and calls it. A changed
constructor or a moved field also needs its sentence. If some changes have one reason, one
sentence can name them all: "`_tuning`, `_sense` and `_collision` move to `ChaseState`, because
only the chase reads them."

### 4. Build the diagram with the story

Do not start with the diagram of all the changes. Start with the classes that the first paragraph
needs. Add the others when the text gets to them. In each step, the reader must know each box on
the screen, or must read about it in that step.

- `focus` lists what the diagram shows. Start small, and add names from step to step. The boxes
  that are there keep their place.
- `pkg.Class` shows the full class. `pkg.Class.member` shows only that member, and the box says
  how many more there are. Use it when a class has twenty members and the text is about two.
- Start on `model: code`, the code of today. Go to the proposal when the reader knows today's code
  and its problem.
- Remove classes from `focus` when the story goes to another part.

**Pick the diagram for the relation that the step explains.** The class diagram has three lines:
"inherits from" (solid, with a triangle), "has a field of" (solid, with an arrow) and "uses" (dashed:
only methods use the class). It is the best diagram for what a class is, what it inherits and what it
holds. When the point of a step is who calls whom, and in what order, another diagram is usually
better:

| The step explains | Show |
| --- | --- |
| What a class is, what it inherits, what it holds | `class` |
| The order of the calls in a plan | `sequence`: put it in the model of the plan |
| The order of the calls in one function of the code | `spine` |
| Where the design is in the system, and which parts know each other | `components` with `lines: structure`: the map, as below |
| Who calls, reads and writes whom in the code | `components` |
| Which package depends on which, and nothing more | `package` |

This is advice, not a rule. A class step can show some "uses" lines. When most of its lines are
"uses" lines, `cdec show` says so: then think again about the diagram of that step.

**A step is one part of the story. It is not one class and not one change.** Put together what the
reader must see together: the class that loses a job and the class that gets it. Keep apart what the
reader can understand alone. Test each step with one question: why does the reader need this now? If
the text of the steps before does not give the answer, the order is wrong.

### 5. Show the map of the design

A class diagram shows the parts of a change. It does not show where the change is in the system. The
map does: a `components` diagram with the classes that change, and the packages around them.

Show it two times when you explain a design:

1. **Near the start, for today**: `model: code` with `lines: structure`. Say what each part does, and
   where the change is.
2. **After the changes, for the plan**: `model: proposal:<plan>` with the same `focus` and the new
   classes. The colours show the new and the removed relations. Say which parts know the new class,
   and which parts do not change. This is the reason for most design decisions.

Select what is on the map. A map of all the code explains nothing.

- `focus` lists the boxes. Name the classes that change, and the **packages** around them. A package
  is one box: the classes in it are folded into it, and their lines become its lines.
- A class that you name with its package keeps its own box. `[orders, orders.Cart]` gives `Cart`
  and one box for the other classes of `orders`.
- Use 5 to 12 boxes. Leave out a part that the text does not talk about.
- `highlight` marks the boxes and the lines that this step is about: `orders.Cart`, `shop`,
  `shop -> PricingPolicy`. Name each one in the text.
- `lines: structure` shows who holds, uses and inherits from whom. It works for a plan, for a
  snapshot, and for each language. `lines: effects` shows who calls, creates, reads and writes whom.
  It needs code in Python, C# or TypeScript, and it is the default there.
- Use the same `lines` for the two maps. If not, the reader compares different things.

Use `lines: effects` for a decision about behaviour: who writes a state, or which calls cross a
context. To find the boxes, run `cdec components --focus orders.Cart,shop,reports` first.

A small change in one class needs no map. `cdec show` gives advice when a long walkthrough has none.

### 6. Put the code where the text needs it

Do not describe code that you can show. Write a paragraph, then show the block that it is about, and
then go on with the text. The reader compares the two with no search.

- Before the block, say what to look at. After it, say what it means.
- Show the old and the new code one after the other when a change replaces a part.
- Mark the words that the paragraph talks about, and name them in the paragraph.

## The order of the story

1. **What it is today.** The part of the system on the map, what it does, and the code that does it.
2. **The problem.** The line or the structure that causes it, and a fact that shows it. Name what
   the next change costs today.
3. **The idea.** The new design in three or four sentences, before any detail.
4. **The changes, one part after the other.** For each one: what goes, what takes over its work,
   why, and the code before and after. Start with the part that the others need.
5. **How it fits.** The map of the plan: who knows the new parts, and what does not change.
6. **The new flow.** Follow one real case from its start to its end through the new parts. A
   sequence shows this best.
7. **What it costs.** The weak points, the risks, what each other part of the code must change,
   and the alternative that you rejected, with the reason.
8. **What is open.** The questions that you need an answer to. Ask them here, and not in each step.

A part can need some steps. A small change does not need all eight parts.

For existing code with no change, use parts 1 and 6: what it is for, its place on the map, its parts, and
then one real case from its start to its end.

## How long

The reader must understand the whole change, and must be able to disagree with it. A walkthrough
that the reader does not understand is too short, also when it has few words. Take more steps and
not longer paragraphs.

| Part | Size |
| --- | --- |
| Walkthrough | As many steps as the story needs. A refactor of some classes needs 6 to 15. |
| Step | One part of the story: 1 to 4 paragraphs, with the code between them. |
| Paragraph | 2 to 5 sentences about one point. |
| Sentence | 20 words or fewer. |
| Title | 2 to 7 words that state the point: "The price rules get an owner", not "PricingPolicy". |
| Extract | 5 to 25 lines, with a `mark`. |

`cdec` gives a warning above 90 words in a paragraph and above 20 steps. It also gives one above
5 extracts in a step, and above 30 lines with no mark. Keep `focus` at 20 classes or fewer.

When the subject is too large, make two walkthroughs: the structure first, the details after.

## The file

```yaml
# walkthrough.yaml
title: Why the price rules leave Cart
steps:
  # The map of today. `shop` and `reports` are packages: each one is one box.
  - diagram: components
    model: code
    lines: structure
    focus: [orders.Cart, orders.Order, shop, reports]
    title: Where Cart is in the system
    highlight: [orders.Cart, shop, reports]
    note: >-
      The package `shop` has the pages that a customer sees. It keeps one `Cart` for each customer.
      `Cart` makes the `Order` when the customer pays. The package `reports` reads each `Order`
      later, and it does not know `Cart`. This walkthrough is about the prices in `Cart`.

  - diagram: class
    model: code
    focus: [orders.Cart.items, orders.Cart.total, orders.Cart.checkout]
    title: What Cart does today
    highlight: [orders.Cart.total, orders.Cart.checkout]
    note:
      - >-
        `Cart` holds the items that the customer selected. It also has two jobs that use these
        items. `Cart.total` computes the price that the page shows, and `Cart.checkout` makes the
        `Order`.
      - symbol: orders.Cart.total
        mark: ["price * (1 - self.discount)"]
      - >-
        The price rule is in the middle of this loop. `price * (1 - self.discount)` gives each
        customer the same discount, and the value comes from a field of the cart.

  # No `diagram`: this step stays on the diagram of the step before.
  - title: A price change can break the checkout
    highlight: [orders.Cart.checkout]
    note:
      - >-
        `Cart.checkout` calls `self.total()` and writes the result on the order. Thus each change
        of a price rule also changes what the checkout charges.
      - symbol: orders.Cart.checkout
        mark: ["self.total() -> Cart.total"]
      - symbol: orders.Cart.total
      - >-
        Last month, two new discounts broke the checkout this way. The next one is a discount for
        each region. It needs three more fields in `Cart`, which has no other use for them.

  - diagram: class
    model: proposal:target.json
    focus: [orders.Cart.total, orders.Cart.discount, orders.Cart.pricing, orders.PricingPolicy]
    title: The price rules get an owner
    highlight: [orders.PricingPolicy, orders.Cart.discount, orders.Cart.pricing]
    note:
      - >-
        The plan separates the two reasons to change. `PricingPolicy` is a new class that knows
        each price rule and nothing about carts. `Cart` keeps the items, and asks the policy for
        each price.
      - >-
        `Cart.discount` goes away. It was the input of the price rule, and the rule is not in
        `Cart` now. `PricingPolicy` has the same value in its own field. `Cart.pricing` takes
        its place, and it holds the policy that the shop gives to each new cart.

  - title: What the new total does
    highlight: [orders.Cart.total, orders.PricingPolicy.price_of]
    note:
      - This is the loop of today, with the rule in it.
      - symbol: orders.Cart.total
        mark: ["price * (1 - self.discount)"]
      - >-
        In the plan, `Cart.total` only adds the prices. The text `price * (1 - self.discount)`
        moves to `PricingPolicy.price_of` with no change. The totals thus stay the same.
      - symbol: orders.Cart.total
        file: src/orders/cart.py
        mark: ["self.pricing.price_of(item) -> PricingPolicy.price_of"]
        text: |
          def total(self) -> float:
              return sum(self.pricing.price_of(item) for item in self.items)
      - symbol: orders.PricingPolicy.price_of
        file: src/orders/pricing.py
        mark: ["item.price * (1 - self.discount)"]
        text: |
          def price_of(self, item: OrderItem) -> float:
              return item.price * (1 - self.discount)
      - >-
        `self.pricing.price_of(item)` is now the only place where a cart gets a price. A discount
        for each region changes `PricingPolicy.price_of`, and no line of `Cart`.

  # The map of the plan: the same boxes, and the new class.
  - diagram: components
    model: proposal:target.json
    focus: [orders.Cart, orders.Order, orders.PricingPolicy, shop, reports]
    title: Only two parts know the policy
    highlight: [orders.PricingPolicy, shop, reports]
    note:
      - >-
        `PricingPolicy` has two users. `Cart` asks it for each price, and `shop` creates it and gives
        it to each new cart. The policy knows neither of them, so a test of a price needs no cart.
      - >-
        `reports` does not change. It still reads the finished `Order`, and it never sees a price
        rule. This is why the policy is not in `Order`.

  - diagram: sequence
    model: proposal:target.json
    target: Checkout
    title: One checkout from start to end
    highlight: [cart -> pricing, place()]
    note: >-
      The customer selects Buy. The `cart` asks `pricing` for the price of each item, and adds
      them. Only then it calls `place()` to make the order. An order thus never has a price that
      changed in the middle of the checkout.

  - diagram: class
    model: proposal:target.json
    focus: [orders.Cart, orders.Order, orders.PricingPolicy]
    title: What it costs, and what is open
    highlight: [orders.Order, orders.PricingPolicy]
    note:
      - >-
        Each place that makes a `Cart` must now give it a `PricingPolicy`. These are two places
        in the shop and eleven tests.
      - >-
        `Order` can also own the price rules. We rejected this, because the page shows a total
        before an `Order` exists.
      - >-
        One point is open. The plan has one `PricingPolicy` for all regions. Do you want one
        policy for each region in this change, or later?
```

`note` is a text, or a list of texts and extracts in the order that the reader meets them. An
empty line in a text starts a new paragraph. Only backticks have a meaning in the text: no other
Markdown renders. Do not paste code in a text. Use an extract.

| `diagram` | Shows | `target` | Names for `highlight` |
| --- | --- | --- | --- |
| `class` | The classes of a model. `focus` shows these classes and hides the others. | None. | `pkg.Class`, `pkg.Class.member`, `A -> B` |
| `package` | The packages of a model. | None. | The package, `A -> B` |
| `sequence` | A sequence of a model. | Its name. | A lifeline, a message, the label of a frame, `A -> B` |
| `activity` | An activity of a model. | Its name. | The text of a node, `A -> B` |
| `spine` | What one function of the code does, in order. | The function. `Class.method` is sufficient when it is the only one. | A step id (`s3`), the text of a step, a lane |
| `components` | The map: how the parts fit together. `focus` selects the boxes, and `lines` says what the lines are. | Nothing (all, then select with `focus`), or a scope: `component:pkg.Class`, `neighbourhood:pkg.Class.method`, `subsystem:pkg`. | A box (a class or a package), `A -> B` |
| `architecture` | The services, stores and topics of the code. | A source file, or nothing. | A container, `A -> B` |
| `code` | No diagram: the story fills the page. | None. | None. Use `mark`. |

- `model` is `code` (the default), `reference`, `proposal:<plan>`, `snapshot:<id>`,
  `history:<id>` or `git:<ref>`. `against` is the older model for the diff colours. A proposal
  uses its own baseline when you give no `against`. Always put a proposal in `model`: it is the
  new side, or its new classes would show as removed.
- A step with no `diagram` takes only `title`, `note`, `highlight` and `see`.
  To change `focus`, write the `diagram` and the `model` again.
- `A -> B` is a line. Write it in the direction of the dependency: `Child -> Base`,
  `Holder -> Type`. In a sequence, it marks each message from A to B.
- With `focus`, put each highlighted class or member in `focus` too. `focus` works on a `class` and on a
  `components` diagram.
- On a spine or a map of components that is larger than the page, always give a `highlight`.
- `spine`, `architecture` and `components` with `lines: effects` need Python, C# or TypeScript code,
  and they show the code only. For a plan, use `components` (its lines are the structure), and put a
  sequence in the model.
- `cdec esd <function>` gives the step ids of a spine.
- `cdec show` refuses an empty diagram. `architecture` is empty when the project has no container,
  compose, Kubernetes, Helm or Terraform file.

## The extracts of the code

An extract is an entry of `note`. `cdec` reads the code and puts the text in the page, so the
reader always sees the real code. With `diagram: code`, the story has the full width, and two
extracts in a row are side by side.

```yaml
  - diagram: code
    title: One call crosses three files
    note:
      - >-
        `CheckoutService.summarize` makes the text of the receipt page. It does not build the
        receipt. It asks `ReceiptFactory` for one.
      - symbol: orders.CheckoutService.summarize
        mark: ["self.receipts.for_cart(cart) -> ReceiptFactory.for_cart"]
      - symbol: orders.ReceiptFactory.for_cart
        mark: ["cart.total() -> Cart.total"]
      - >-
        `ReceiptFactory.for_cart` does not compute a price. It calls `cart.total()`. Thus a new
        price rule changes `Cart.total` only, and the receipt follows.
      - symbol: orders.Cart.total
```

| Key | Meaning |
| --- | --- |
| `symbol` | A function, a method or a class. `Class.method` is sufficient when it is the only one. Add `file` for a symbol of another codebase or language. |
| `file` | A file of the project, for a part that is not a symbol: a configuration, a query, a test. With no `lines`, the extract is the text around the marks. |
| `lines` | Lines of `file`, for example `12-40`. A line number is wrong after the next edit, so prefer `symbol` or a mark. |
| `mark` | The words that the text is about, copied from the code. `first words ... last words` marks all the text between. |
| `at` | `code` (now, the default) or `git:<ref>` (the text at a revision). |
| `text` | Code that does not exist yet. Give `file`, the file that will hold it, and `symbol`, its name. The page shows it as **planned**. |

- **Link the parts.** `text -> X` in `mark` links that text to the extract `X` of the same step.
  `X` is its `symbol` or its `file`. The page puts one number on the two: ① after the text, and ①
  on the extract. Put the caller first. Read both parts before you link them. `cdec` finds the
  text, but it does not prove the call.
- **Link what a search does not find.** An event name, a route or a key of a configuration
  joins two files with no call. Mark it at both ends.
- **Show before and after** with the same `symbol` two times, the first one with
  `at: git:<ref>`.
- **Show planned code** with `text`, below the code of today that it replaces. A proposal has no
  source, so this is how the reader sees what does the work of a removed member. Write only the
  lines that matter, and keep the names of the proposal.
- The code belongs to its step. When a later step is about the same code, repeat the extract with
  another mark. The reader does not go back to look for it.
- Name the method and not the class. A long extract hides the lines that are far from a mark.
- The reader can select a line number and comment on it. `cdec comments` then gives the file
  and the line. After you change that code, run `cdec show` again: the page keeps the old text.

## The language

- Put the point in the first sentence of a paragraph. Put the reason after it.
- Connect the steps. Start a step with what the step before left open.
- Say why. But say what too, when the reader cannot know it from the diagram.
- Use the active voice and simple tenses: "`Cart` asks the policy", not "The policy would then
  be asked by the cart".
- Use facts: "two price changes broke the checkout", not "this is hard to maintain".
- Delete filler: robust, seamless, leverage, simply, in order to, it is worth noting.
- Do not refer to the chat. Another reader did not see it.

Wrong, because the reader learns nothing that the diagram does not show:

> The chase handler becomes a state object. Tuning and sense are injected, and the old step
> constructor goes away.

Correct, with the names, the context, the reason and the replacement:

> Today `NpcFsmStep` creates one `ChaseHandler` for each frame. Its constructor gets `_tuning` and
> `_sense` only to give them to that handler. In the plan, `NpcFsm` makes one `ChaseState` at the
> start, and `ChaseState` holds the two itself. `NpcFsmStep` thus has no use for them, and its
> constructor goes away.

## Before you show it

Read the file from the first step, as a person who sees this code for the first time.

1. Does each class have one sentence that says what it is, where it comes in?
2. Is each name in backticks, and exactly as in the code?
3. For each red element on a diagram: does the text of that step say why it goes, and what does its
   work now?
4. For each green element: does the text say what it is for, and who uses it?
5. Does a map show where the change is in the system, with only the boxes that the text needs?
6. Does each block of code have a sentence before it or after it that says what to look at?
7. Can the reader say what the next developer does in a different way after this change?

`cdec show` checks a part of this. It gives a warning for a class that the text names in common
words, and for a marked element that the text does not name. It also gives one for a removed or new
element that no text explains. Correct each of these warnings before you tell the reader to look.
The warning about "uses" lines is advice: change the diagram, or keep it when the reader needs the
classes themselves.

## Show it and read the answers

```bash
cdec propose target.json --no-browser   # only for a proposal: save the model first
cdec show walkthrough.yaml              # opens the browser, or refreshes the open tab
cdec comments                           # the answers of the reader
```

- The command checks each step. If a name does not exist, it shows nothing and gives the near
  names. Correct the file and run it again.
- The command starts a viewer in the background when none runs, and it returns.
- After `cdec show`, say in one sentence what the walkthrough explains, and what is open. Do not
  repeat it in the chat. Then end your turn.
- Run `cdec comments` when the reader says that they are done, and before each change of the
  design. `NEW` marks a comment that you did not read before. A comment with no step is about the
  whole walkthrough.
- `cdec comments --wait 120` returns when the reader selects **Send to the agent**. Use it only when the
  reader asks you to wait. After one time-out, end your turn.
- **Send to the agent** also stops the viewer that `cdec show` started. That is not a fault:
  `cdec comments` still reads the answers, and the next `cdec show` starts a new viewer.
- **Read the decision.** When the steps show a proposal that waits, the reader decides on the last page.
  `cdec comments` prints the decision, and `cdec_comments` returns it in `decisions`:

  | Output | Meaning | Do |
  | --- | --- | --- |
  | `APPROVED <plan>` | The plan is the goal now, and it waits no more. | Do not run `cdec reference set` or `cdec plan accept`. Go on with the next phase. |
  | `DISMISSED <plan>` | The reader does not want this plan. | Read the comments, and ask what to do. |
  | No decision | The reader selected **Not yet**, or did not answer. | It is not an approval. Answer the comments, and show the walkthrough again. |

- The approval is for the version on the page. If you change the model after it, propose and show it again.
- If the reader approves in the chat and not on the page, record it: `cdec plan accept <plan>`. If not,
  the project continues to show the plan as waiting. A review with no comment is not an approval.
- The Project page keeps the last walkthroughs that got an answer in **Recent reviews**.

With the MCP tools, `cdec_show` takes `title` and `steps`, and `cdec_comments` gives the
answers.

## Iterate

1. Read all the comments. Put them in two groups: the design is wrong, or the text is not clear.
2. For a wrong design, change the model and run `cdec propose`.
3. For a text that is not clear, find what the reader did not know. Add that context in the step
   where the reader needs it, or in a new step before it. Other words for the same text do not help.
4. Read the other steps again. A change of the design can make their text wrong.
5. Run `cdec show` with the **same `title`**. The tab refreshes, and the comments stay. A comment
   follows its step by the title of the step, so keep the titles that are still correct. Add
   `--step N` to move the reader to the first changed step.
6. Say in the chat what changed, and how you answered each comment. Also say what you did not
   change, and why.

Stop after three rounds on one decision. Then show the two alternatives as two steps, with the
cost of each, and ask the reader to choose.

## Save it as a document of the project

When the reader is happy with the explanation, save it. The file tells later readers why the
project is the way it is, and which alternatives the team rejected. The review in the browser
does not stay: the next `title` replaces it.

```bash
cdec walkthrough save        # writes .cdec/walkthroughs/<time>-<title>.yaml
```

1. Read the text again for a reader who was not there. Remove the questions, state the decisions,
   and keep the rejected alternative. Show it one more time with `cdec show` and the same `title`.
2. Ask the reader if you can save it. The file also keeps their name and their comments.
3. Commit the code that the steps show. Ask before you commit. The document names this commit.
4. Run `cdec walkthrough save`. The reader can also select **Save as a document** on the last page. Then commit the
   files that the command names.

The document is the final version of what the reader saw. It stays the same when the code changes. The
text and the code are in the file. The diagrams are not: each step names a full model, the snapshot of
the code or the plan, and what to show of it. The command adds a snapshot to the Timeline when the code
has none. The commit only says which version of the project that was.

- If the command says that the commit "has another version" of a file, the code was not in git. Commit
  it and save again. The second save replaces the file.
- `focus` is a filter on the full class diagram. From the document, the reader can select **Open the
  full model** or **Compare with the code of today**.
- Do not delete a snapshot or a plan that a walkthrough shows. `cdec` refuses it and names the
  walkthrough.
- To explain a plan, save it with `cdec propose` first. A walkthrough names the plan file. To change
  the plan later, run `cdec propose` again: it keeps the old version in `reviewed/`. Do not edit the
  plan file by hand, or the steps that show it lose their diagram.
- If the command says that a model "is not a model that stays", the plan changed after the last
  `cdec show`. Show the walkthrough again, let the reader see it, and then save.
- The save refuses `against: view:<name>`. Use a snapshot or `git:<ref>` as the older model.
- A new snapshot can end a locked plan, when the code already matches that plan.
- The save uses what `cdec show` showed last. If you edit the code after it, run `cdec show` again
  with the same `title`, let the reader see it, and then save.

Save a walkthrough of a decision, or of a flow that each new developer asks about. Do not save one
for a small question.

### Read the earlier decisions first

Before you plan a change, look for the reasons of the code that it touches:

```bash
cdec walkthrough list PricingPolicy        # a class, a file, a word or a snapshot id. Nothing: all
cdec walkthrough open pricing-policy       # in the browser, as it was when it was saved
```

The list gives the YAML file of each one. Read that file: it has the reasons, the code of that time
and the comments. The code can be different now. A list line says when a later decision replaced it.

### Name an earlier decision

```yaml
title: One policy for each region
replaces: why-the-price-rules-leave-cart   # this decision is not valid now
steps:
  - diagram: class
    focus: [orders.PricingPolicy]
    title: The region was open
    highlight: [orders.PricingPolicy]
    see: ["why-the-price-rules-leave-cart#6"]
    note: >-
      The first decision had one policy, and it left the region open. The second country has its
      own discounts, so one policy is not sufficient now.
```

- `see` in a step names what the paragraph builds on. The reader selects it, and that
  document opens on that step. `#6` is the step. `history:<id>` names an entry of the decision log.
- `replaces` is next to `title`. The earlier walkthrough then shows the name of the new one.
- Use the id, or its part after the time. Do not change the text of an old decision: make a new
  walkthrough that replaces it.
- Say in the note what the earlier decision was. A reader must understand the step with no click.

With the MCP tools: `cdec_walkthroughs` gives the list, and the full text for one `id`.
`cdec_walkthrough_save` and `cdec_walkthrough_open` are the other two commands, and `cdec_show`
takes `replaces`.

For a full area and not one decision, use the `cdec-codebase-tour` skill, and make a walkthrough
of its main flow.

## Do not do these things

- Do not make one step for each class or for each change. A walkthrough follows the story.
- Do not put all the changes on the first diagram.
- Do not ask the reader to agree with a step. The answer is about the whole.
- Do not highlight half of the diagram or of the extract. When all is marked, nothing is.
- Do not use code to fill a step. An extract that the text does not talk about is noise.
- Do not hide a weak point. Say it, and the reader can decide.
- Do not write a reason that you do not know. Ask the team, or say that it is open.
