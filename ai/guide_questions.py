"""Retrieval hints for the app guide (docs/policies/guide-*.md): ways people ask about what each guide section covers.

Matching only: these lines are added to a section's searchable text and are never shown to the user. They are written by
category (the action or topic and its everyday paraphrases), so a differently worded question still finds its section.
Key: guide file name -> {a part of the section heading: [paraphrases]}.
"""

GUIDE_QUESTIONS = {
    "guide-my-day.md": {
        "How to work through the day": [
            "how do I record that an outlet visit is finished",
            "how do I complete a visit and record its outcome",
            "what do I press after I finish a visit",
            "what outcome do I pick when the owner is away or the outlet is shut",
            "what do I do when I cannot get into an outlet",
            "how do I skip an outlet I cannot reach",
            "how do I close my working day",
            "what do I do step by step during my day",
            "what should be done before I close the day",
            "can I add a note or comment about an outlet visit",
            "is there a place to type remarks or notes for a visit",
            "how do I start the working day and begin my visits",
            "what is the first thing I do in the morning",
            "how do I get going on my beat",
        ],
    },
    "guide-check-in.md": {
        "How to check in": [
            "how do I register my arrival at an outlet",
            "how do I start a visit",
            "which button records that I am at the outlet",
        ],
        "genuine": ["what makes the app reject a visit", "what makes a visit valid"],
        "forget to check out": [
            "what if a visit is left open",
            "I did not press check out after a visit",
            "what happens to a visit I never closed",
        ],
    },
    "guide-nudges-and-bell.md": {
        "How to send a nudge": [
            "how do I remind or chase someone below me",
            "how do I ping a team member",
            "how do I get a message to someone under me as a reminder",
            "how do I alert one of my reports",
        ],
        "not read": [
            "what happens when someone ignores a reminder",
            "what if a reminder is never acknowledged",
            "does an ignored reminder escalate",
        ],
        "The bell": ["where do I see my alerts", "what does the notification icon show"],
    },
    "guide-escalations.md": {
        "How escalations work": [
            "how do I raise or open an escalation",
            "can I create an escalation myself",
            "who starts an escalation",
            "is an escalation manual or automatic",
        ],
        "How to reply": ["how do I answer or respond to an escalation"],
        "reaches you": ["how do escalations get to me", "where do I find the escalations about my people"],
        "resolved": [
            "when is an escalation closed",
            "how does an escalation get cleared",
            "what happens after the cause of an escalation is fixed",
        ],
    },
    "guide-dashboard.md": {
        "What the labels mean": [
            "how is the score calculated",
            "how is the score computed",
            "what counts towards the score",
            "what are the score bands",
            "what do the colours on the dashboard mean",
        ],
        "What it shows": ["what do the dashboard cards show", "what is on my dashboard"],
    },
    "guide-team.md": {
        "What you can do on the Team page": [
            "where do I find the people below me who missed their target",
            "how do I spot weak performers in my team",
            "how do I look at one person's checklist",
        ],
        "Who can see": [
            "can I look at someone else's team",
            "who is allowed to see which numbers",
            "which people can I see",
        ],
        "Colours": ["what does a colour in the team table mean", "why is the team table not coloured"],
    },
    "guide-tasks.md": {
        "How to assign a task": ["how do I give work to a person below me", "how do I set a due time for someone"],
        "What you can do with a task": [
            "how do I mark a task finished",
            "how do I postpone a task",
            "how do I hand a task up to my manager",
        ],
    },
    "guide-messages-and-chat.md": {
        "How to send a message": [
            "how do I write to a colleague",
            "how do I tag a person in a chat",
            "how do I email a message from the chat",
        ],
    },
    "guide-admin.md": {
        "What the Admin page does": [
            "how do I move to the next demo day",
            "how do I run the morning job",
            "how do I trigger the evening re-plan",
        ],
    },
    "guide-beat-plan-and-approval.md": {
        "Approval": [
            "how do I get a changed plan cleared",
            "what does waiting for approval mean",
            "why can I not check in because of my plan",
        ],
        "re-plan": ["how does the evening re-plan work", "how do missed outlets get carried to the next day"],
        "How to approve": [
            "how do I approve or accept a plan from my DSR",
            "where do I sign off a pending plan",
            "how do I approve a changed beat for tomorrow",
            "how do I send a plan back",
        ],
        "Who can change": [
            "can I edit my beat once it is approved",
            "how do I modify an approved plan or route",
            "can a DSR alter the outlets in a plan",
        ],
    },
    "guide-checklist.md": {
        "Where to see": ["where do I see what is left to do today"],
        "Statuses": ["what do the checklist statuses mean"],
        "Colours": ["what does a red item mean", "why is an item shown in red", "what do the badge colours mean"],
    },
}
