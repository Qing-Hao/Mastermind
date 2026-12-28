# How to use Mastermind

Mastermind is where the team keeps its plan: what we want to build, when, and
what we are working on this fortnight. This guide shows how to use it through
situations you will meet. You don't have to read it from top to bottom.

Open the app's address and you are in the view this guide describes. To read the
guide later, press **How to use it** at the bottom of the sidebar.

The sidebar on the left has five places:

| Place | What it is for |
|---|---|
| **Home** | What needs attention today, your own tasks, and what is due soon |
| **Plan** | Every project over time, and the ideas we have not agreed to yet |
| **Sprint** | The work of one fortnight: who does what, and how far it is |
| **Wins** | What we achieved, and what other people said about it |
| **Issues** | Open issues from our code repositories, to read. You only see this if your team has switched it on |

Under them is the list of **Projects**, with two tabs: **Plan** (work with a
plan) and **Live** (what people are using now).

## Pick your situation

| What is happening | Go to |
|---|---|
| I just joined, or I was away | [1. I'm new here](#1-im-new-here-what-do-i-look-at-first) |
| Somebody had a good idea | [2. I have an idea](#2-i-have-an-idea-for-a-project) |
| We agreed to build it | [3. The idea is approved](#3-the-idea-is-approved-and-needs-a-plan) |
| We will be late, or early | [4. A date has to move](#4-a-date-has-to-move) |
| The fortnight is ending | [5. Start a new sprint](#5-the-fortnight-is-ending-and-we-start-a-new-sprint) |
| I'm working on my tasks | [6. Daily work](#6-im-working-on-my-tasks-today) |
| Something urgent came in | [7. Something urgent](#7-something-urgent-came-in) |
| The work is finished, and people use it | [8. Finished, and in use](#8-the-project-is-finished-and-people-are-using-it) |
| Somebody thanked us, or we shipped | [9. Share a win](#9-somebody-thanked-us-or-we-shipped-something) |
| A colleague is on the same page | [10. Two people at once](#10-two-of-us-are-editing-at-the-same-time) |
| A task was changed or removed by mistake | [11. Put it back](#11-something-in-the-sprint-was-changed-by-mistake) |

## 1. I'm new here. What do I look at first?

**When:** your first day, or any morning.

1. Press **Home**.
2. Read the three boxes at the top: what needs attention, how many tasks are on
   your plate, and which day of the sprint it is.
3. Read **Needs attention**. A row is there for one of these reasons:
   - **late**: a phase or a checkpoint is past its date.
   - **challenge**: somebody wrote down a problem that needs a discussion.
   - **same cause**: a project's dates keep moving for the same reason.
   - **ready to finish** or **ready to close**: the work looks done, and somebody
     has to confirm it.
4. Read **On your plate**. These are the open sprint tasks where you do the work
   (**PIC**, the person in charge) or check it (**Review**).
5. Press any row to open it. Press a project in the sidebar to read its goal,
   its plan and its **Notes**.

![Home: three boxes at the top, then the lists Needs attention, On your plate and Coming up](guide/home.png)

**You should see** where the team stands in about a minute. The red number beside
**Home** is the number of rows that need attention.

**Good to know:** the list is the same for everybody. It is not a list of your
mistakes, and you can't dismiss a row. It goes away when the plan is right again.

## 2. I have an idea for a project

**When:** somebody says "we should build this", and nobody has agreed yet.

1. Press **Plan** and go down to **Ideas**.
2. Type the name in **New idea, then Enter**, and press Enter.
3. Press the idea to open it.
4. Fill in the boxes for the goal, such as **Goal**, **Objective** and **Success
   criteria**. Short answers are fine.
5. Press **Owner** and pick who answers for it.

![An idea's page: its owner and goal, and a box that says this is still an idea](guide/idea.png)

**You should see** the idea under **Ideas** in the sidebar.

**Good to know:** an idea stays an idea until somebody promotes it. You can plan
it and change its dates freely, and nobody is asked for a reason.

## 3. The idea is approved and needs a plan

**When:** the team agrees to do it.

Three words first:

- A **phase** is a part of the work that takes some weeks.
- A **deliverable** is one thing a phase produces, such as "Search page".
- A **checkpoint** is a result you aim for, such as "First team on the library".

Then:

1. Open the idea. Under **Plan**, press **Add a phase or checkpoint** and choose
   **Phase**.
2. Give it a name, **How many weeks** and **Points** (story points, the size of
   the work). Press **Add phase**.
3. The phase opens. Press **Add a deliverable**, type a name and press Enter.
   Repeat for each thing it produces.
4. Press **Add a phase or checkpoint** again and choose **Checkpoint**. Say what
   you are aiming at. Press **Add checkpoint**.
5. Press **Lay out 3 undated** (the number is how many phases have no date) and
   pick the first day. The phases are placed one after another.
6. Press **Promote to the roadmap**.

![A plan in weeks: one phase is open with its deliverables, and a checkpoint is at the end](guide/plan.png)

**You should see** the project under **In flight** in the sidebar, and its status
change from **Idea**. Press the status to read why it says what it says.

While the work goes on, tick each deliverable when it is done, change the phase's
**Status**, and point at a checkpoint and press **Reach** when you get there.

**Good to know:**

- **Promote to the roadmap** stays grey until there is a checkpoint.
- The Timeline on **Plan** hides ideas, finished projects and projects that are
  still being planned. If yours is missing, press **Filter** and pick its status.
- The yellow line "things to look at" is advice. It never stops you.

## 4. A date has to move

**When:** a phase or a checkpoint will not land on its date.

1. Open the project and press the phase. Press the date under **Starts** and pick
   the new day. Or change **Weeks** if the work is longer. For a checkpoint,
   press its name, then the date under **Target**.
2. A window opens. Read it before you go on: it shows how far the date moves, and
   **What it knocks on**.
3. If later dates should move too, tick them. They are not ticked for you.
4. Pick a **Cause** and write one sentence.
5. Press **Move 1 date** (the number is how many dates will change). To change
   nothing, press **Put it back**.

![The window that asks why a date is moving, with a cause, a sentence, and a later date ticked to move too](guide/move-date.png)

**You should see** the new date, and the move under **Dates moved** on the
project's page.

**Why it asks:** once a project is promoted, other people count on its dates. Two
moves for the same cause show the team that the cause needs solving, not only the
date. Nobody approves the move, and any date is accepted.

**Good to know:** on **Plan** you can also drag a phase left or right, one week at
a time. The same window opens before anything changes.

## 5. The fortnight is ending and we start a new sprint

**When:** the last day of a sprint, or the first day of the next one.

1. Press **Sprint**. At the end of the page, open **Sprint Summary** and write what
   was completed, and why something was not.
2. Press **New sprint**. You see the unfinished tasks of the last sprint, all
   ticked. Untick what you will not continue.
3. Check the day under **Starts**. A sprint is two weeks long.
4. Press **Create Sprint 3 with 2 rows** (your numbers will be different).
5. In the new sprint, write the **Sprint goal** at the top, in one sentence.
6. Press **Planning** if it is not chosen already, and look at **Due soon**. It lists the phases that end before this sprint does.
   Press **Add row** beside a deliverable to plan it.
7. Under **Capacity**, write how many days each person has, and their leave. Press
   **Add a person** if somebody is missing.

![The New sprint window: unfinished tasks with ticks, a start day, and the Create button](guide/new-sprint.png)

**You should see** the new sprint with the tasks you kept. Each one has its link,
PIC, points, priority, reviewer and remarks, and its status is **Not Started**
again. The old sprint is not changed.

**Good to know:**

- The tasks come from the newest sprint in the list, not from the sprint you are
  looking at. If somebody has already made the next sprint, you would be making
  the one after it. To see all of them, press the sprint's name at the top.
- Nothing adds up the days or the points for you, and nothing warns you that a
  sprint is too full. That is for the team to say.
- To change what every new sprint starts with, press the three dots at the top of
  the page and choose **Edit the template…** Sprints that exist already stay as
  they are.

## 6. I'm working on my tasks today

**When:** every day.

**Add a task**

1. Press **Sprint**. Under **Product Work** (or **Enablement / Platform Work**
   for work on our own tools), press **Add row**.
2. Type what the task is and press Enter. Type a **subtask** and press Enter for
   the next one. On an empty subtask, Enter takes you on to **PIC**.
3. Pick the **PIC**, then fill in **SP** (story points) and **Status**.
4. On the small line under the task, press **Priority** to choose High, Medium or
   Low, and type who checks the work in **Reviewer**.

**Link it to the plan**

5. A new task says **extra** in front. Extra means "not part of a project's plan".
   Press **extra**, choose the project, then the deliverable. The tag becomes a
   number such as **D-3**, and the task moves under its project.

**Keep it up to date**

6. Tick subtasks as you finish them, and press the **Status** to change it.
7. If you can't continue, choose **Blocked**. A box asks **What is it waiting
   for?** Write it, so people can help you. You can leave it empty.

![Product Work: tasks under their projects, with subtasks, and a blocked task that says what it waits for](guide/sprint.png)

**You should see** the **SP done** number at the top go up when a task is
**Done**.

**Good to know:**

- **at risk** on a task means its phase ends before the sprint does, and the task
  is not done.
- Finishing a task does not tick the deliverable. Tick it on the project's page
  when the whole thing is ready.
- If two people share a task, write their shares in **PIC**, such as
  `@sam 60% @avery 40%`. They must add up to 100%.

## 7. Something urgent came in

**When:** you stop your planned work to help somebody or fix something.

1. Press **Sprint** and go to **Unplanned / Interrupt Work**. Press **Add row**.
2. Type what happened and press Tab. Today's date is already there.
3. Pick the **PIC**. Under **Time**, write how long it took: `2h`, `90 min` or
   `1h 30m`.
4. Under the task, fill in **Purpose** and **Impact or remarks**.
5. If it was about something people already use, press **extra** and choose it
   under **Live projects**.

![Unplanned work with a date, a person and a time, and the list where you choose the live project it was for](guide/urgent.png)

**You should see** the project's name in front of the task. The project's page now
lists it under **What came up**.

**Good to know:** a time in days, such as `1d`, can't be read, because nothing says
how many hours a day is. The page then says **not read as time**. Write hours.

## 8. The project is finished and people are using it

**When:** you have pressed **Reach** on every checkpoint.

1. Open the project. A green box says **Every checkpoint is reached.** Press
   **Mark finished**.
2. Write what was delivered, in 200 characters or less.
3. If people use it, tick **It is live now**.
4. Press **Finish**.

![The Mark finished window: what was delivered, and a tick for It is live now](guide/finish.png)

**You should see** the project under the **Live** tab in the sidebar. Its page
now has:

- **Log**: what you learn about it, one line at a time.
- **What came up**: the sprint tasks that name it.
- **Enhancements**: for bigger new work, press **Plan an enhancement**. It
  becomes a project of its own, and the two pages name each other.
- **How it was built**: its goal, phases and dates. Press it to open them.

![A live project's page: the log, what came up, and the enhancements](guide/live.png)

**Good to know:**

- The log is for things to remember, not things to do. Work goes in a sprint.
- People often use something before it is finished. On the project's page, press
  **Not live yet** beside **In use**.
- For a system that never had a plan here, open the **Live** tab and press the
  **+** beside **Projects**.
- If a project stops before it is finished, point at its **Plan** heading, press
  the three dots, and choose **Close without finishing…**

## 9. Somebody thanked us, or we shipped something

**When:** any time. Small ones count.

1. Press **Wins**, then **Share a win**.
2. Choose **We achieved it** or **Somebody recognised us**.
3. Write what happened. If you don't know how to begin, press one of the examples.
4. If somebody said it, fill in **Who said it?** Under **About**, pick the
   project, or leave **The whole team**.
5. Add a link, or up to three pictures. You can paste a screenshot.
6. Press **Share it**.

![The Share a win window, filled in with what the Finance team said](guide/win.png)

**You should see** it at the top of **Wins**, and on the project's page if you
picked one.

**Good to know:** when you press **Reach** on a checkpoint, the message at the
bottom offers **Share it as a win**, with the sentence already begun.

## 10. Two of us are editing at the same time

**When:** you see a coloured circle at the top right.

1. Point at the circle to see who it is and which page they are on. A pale circle
   is somebody on another page. Press it to go where they are.
2. A box with a **coloured edge** and a name is one they are typing in. You can
   read it, but you can't change it until they leave it. Everything else on the
   page is yours to edit.
3. If they have not typed for half a minute, **Take** appears beside their name.
   Press it to use the box yourself. Nothing they typed is lost.

![A project page while jordan edits the goal: their circle at the top right, and a coloured edge round the goal](guide/together.png)

**You should see** their changes appear on your page as they save them.

**Good to know:** if you both still change the same thing, the second save is
stopped and a message tells you so. Nothing is written over. On the Sprint page
your words stay in sight, so you can copy them. Look at the new value, then type
yours again if it should still change.

## 11. Something in the sprint was changed by mistake

**When:** a task is gone, or it does not say what it said yesterday.

1. Press **Sprint**, then **History** at the top of the page.
2. On the left, choose a time. On the right you read what changed: each task, and
   what it said before and after.
3. To bring back one task, press **Put these back** beside a changed task, or
   **Put this task back** beside a removed one. Everything else stays as it is.
4. Only if the whole sprint went wrong: press **Put the whole sprint back to before
   this**, read the warning, and press **Yes, put it back**.

![The history of a sprint: who saved and when on the left, and on the right a task whose points and status changed, and a task that was removed](guide/history.png)

**You should see** the task as it was before. This is a change too, so it is in the
history, and you can undo it the same way.

**Good to know:**

- Putting the whole sprint back also removes what everybody did after that time.
  Try one task first.
- Changes within about ten minutes are one entry. If two people saved in that
  time, you see both names, and not who typed which word.

## Small things worth knowing

**Keys on the Sprint page**

| Key | What it does |
|---|---|
| Enter | Adds a subtask. On an empty subtask, goes on to PIC |
| Shift + Enter | Starts the next task |
| @ | Names a person. They are not notified |
| ↑ ↓ | Moves to the row above or below |
| Backspace | Removes a task or subtask that is empty |

- **Search:** press Ctrl K on any page and type two letters or more. It finds
  projects, phases, deliverables, checkpoints and sprint tasks. `D-5` finds
  deliverable 5.
- **Undo:** after most changes, a message at the bottom has an **Undo** button. It
  stays for about eight seconds.
- **Who changed this?** Point at a field on a project. If it was changed, you see
  who did it, when, and the old value.
- **Settings are shared.** What you change in **Settings** changes for the whole
  team. **Dark** and **Light** are only for you.
- **What's new:** the bottom of the sidebar shows the version you are on. Press it
  to read what changed. A blue dot means there is something you have not read.
- **The sprint as text:** the three dots on the Sprint page open the whole file.

**What the app never does for you**

- **It never moves a date by itself.** It tells you when something is late, or
  when two dates don't fit. You decide.
- **It never finishes a project by itself.** A person says that it is done.
- **It never scores or ranks people.** Everybody sees the same pages. A name on a
  task tells you who to ask. The year in review adds up finished work, as a start
  for a conversation, and it does not rank anybody.
- **It never sends messages.** If something is urgent, talk to the person.

**Going back to the classic view:** press **Classic view** at the bottom of the
sidebar. To come back, press **New view** in its sidebar. Both views show the same
data, so nothing is lost when you change. The Live tab is only in the new view.

## Questions people ask

**A task from an old sprint is still on my plate. Why?** It was not finished, and
nobody carried it over. Open that sprint and change its status. When a task *was*
carried over, work on the one in the new sprint and leave the old one as it is: if
both say **Done**, the points are counted twice.

**I removed a task from the sprint. Is its deliverable gone?** No. The task leaves
this sprint only. The deliverable stays in the project's plan.

**Where did my finished project go?** Two weeks after it is finished it moves to
**Archive**, at the bottom of the project list. Press **Archive** to open it. A
live project stays under **Live**.
