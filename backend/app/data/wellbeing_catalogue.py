"""Microsteps and challenges content catalogue, v1.0.

Source: the "Microsteps and Challenges Content Approval Catalogue" supplied by
the Product & Wellness Team. Status in that document: DRAFT - FOR CLINICAL AND
CONTENT REVIEW.

Nothing here is published to members on import. Every item is seeded as a draft
and only becomes available to the recommendation engine once every review area
in `required_reviews` has recorded an APPROVE decision for the item's current
version (see app/services/content_review.py). That implements the document's
publication rule.

Editing the text below and re-running scripts/seed_wellbeing_catalogue.py bumps the
item's version, which invalidates earlier approvals and sends it back for
review - deliberately, so published wording can never drift away from what was
approved.
"""

# Review areas required for every item, on top of its domain-specific one.
BASELINE_REVIEWS = ["language", "safety", "final"]

# Domain reviewer per content category (Part D of the catalogue).
CATEGORY_REVIEWS = {
    "mental_wellbeing": ["psychology"],
    "social_wellbeing": ["psychology"],
    "stress": ["psychology"],
    "sleep": ["medical"],
    "hydration": ["medical"],
    "condition_management": ["medical"],
    "general_wellbeing": ["medical"],
    "physical_activity": ["exercise"],
    "workplace_wellbeing": ["exercise"],
    "nutrition": ["nutrition"],
}


def required_reviews(area: str) -> list[str]:
    return CATEGORY_REVIEWS.get(area, ["medical"]) + BASELINE_REVIEWS


# Follow-up questions the AI may ask after a microstep, per category.
FOLLOW_UPS = {
    "mental_wellbeing": "How are you feeling after taking that break?",
    "sleep": "Did you manage to follow your bedtime routine?",
    "physical_activity": "Were you able to fit some movement into your day?",
    "nutrition": "Was it easy to include vegetables or fruit today?",
    "hydration": "Do you usually remember to drink water during the day?",
    "social_wellbeing": "Did connecting with someone make a difference to your day?",
}

# Safety notes shown with the step and given to the model, drawn from each
# category's "Review considerations" in the catalogue.
SAFETY = {
    "physical_activity": [
        "Choose a pace and range of movement that suits your ability. If you have an injury, a disability or a "
        "health condition that affects activity, check with your clinician first.",
    ],
    "nutrition": [
        "If you have a medical dietary requirement, follow the advice your clinician has given you.",
    ],
    "hydration": [
        "If your clinician has asked you to limit fluids, follow their advice instead.",
    ],
    "mental_wellbeing": [
        "If you are finding things very difficult, you can ask to speak to a person at any time.",
    ],
    "social_wellbeing": [
        "Only reach out to people you feel safe with. You can ask to speak to a person at any time.",
    ],
}

# (code, area, title, member-facing description, minutes, duration_label)
# `minutes` is a representative number used only for ordering shorter steps
# first; `duration_label` is what the member is shown.
MICROSTEPS = [
    # Category 1: Mental and emotional wellbeing
    ("MS001", "mental_wellbeing", "Take a breathing break",
     "Take three minutes to pause, relax your shoulders and breathe comfortably.", 3, "3 minutes"),
    ("MS002", "mental_wellbeing", "Name how you feel",
     "Take a moment to identify and acknowledge how you are feeling today. There is no right or wrong answer.", 2, "2 minutes"),
    ("MS003", "mental_wellbeing", "Take a mindful pause",
     "Step away from what you are doing and spend a few moments noticing your surroundings.", 3, "3 minutes"),
    ("MS004", "mental_wellbeing", "Write down your thoughts",
     "Take a few minutes to write down something that has been on your mind. You don't need to solve everything immediately.", 5, "5 minutes"),
    ("MS005", "mental_wellbeing", "Do something you enjoy",
     "Make time for one small activity that brings you enjoyment or helps you relax.", 10, "10 minutes"),
    # Category 2: Sleep and rest
    ("MS006", "sleep", "Create a bedtime routine",
     "Choose one relaxing activity to include in your bedtime routine tonight.", 10, "10 minutes"),
    ("MS007", "sleep", "Reduce screen time before bed",
     "Try putting your phone or other screens aside shortly before bedtime.", 20, "20 minutes"),
    ("MS008", "sleep", "Prepare your sleeping space",
     "Make one small change to help your sleeping environment feel more comfortable and relaxing.", 5, "5 minutes"),
    ("MS009", "sleep", "Keep a regular sleep routine",
     "Consider going to bed and waking up at consistent times where your schedule allows.", 1, "Daily habit"),
    ("MS010", "sleep", "Take a proper rest break",
     "Give yourself a short opportunity to rest during the day when you need it.", 5, "5-10 minutes"),
    # Category 3: Physical activity and fitness
    ("MS011", "physical_activity", "Take a short walk",
     "If comfortable and safe for you, take a short walk today. Choose a pace that suits your ability.", 10, "10 minutes"),
    ("MS012", "physical_activity", "Stretch your body",
     "Take a few moments to gently stretch your shoulders, arms and legs within your comfortable range of movement.", 5, "5 minutes"),
    ("MS013", "physical_activity", "Move during work breaks",
     "If you have been sitting for a while, take a short movement break.", 3, "3-5 minutes"),
    ("MS014", "physical_activity", "Choose the stairs",
     "If suitable for your fitness and mobility, consider taking the stairs instead of the lift.", 2, "As convenient"),
    ("MS015", "physical_activity", "Try an enjoyable activity",
     "Choose an activity you enjoy, such as dancing, walking, cycling or playing with your children.", 15, "10-20 minutes"),
    # Category 4: Healthy eating and nutrition
    ("MS016", "nutrition", "Add vegetables to a meal",
     "Consider including an additional serving of vegetables in one of your meals today.", 5, "One meal"),
    ("MS017", "nutrition", "Include a fruit",
     "If available and suitable for you, include a piece of fruit in your daily meals.", 5, "One meal or snack"),
    ("MS018", "nutrition", "Plan one balanced meal",
     "Think ahead about one meal that includes a variety of nutritious foods available to you.", 5, "5 minutes"),
    ("MS019", "nutrition", "Eat mindfully",
     "Take time to enjoy one meal without rushing or unnecessary distractions.", 10, "One meal"),
    ("MS020", "nutrition", "Notice your eating habits",
     "Reflect on how your daily routine affects when and how you eat.", 3, "3 minutes"),
    # Category 5: Hydration
    ("MS021", "hydration", "Keep water nearby",
     "Keep drinking water within reach during your day so it is easier to drink when you feel thirsty.", 1, "Daily habit"),
    ("MS022", "hydration", "Take a water break",
     "Take a moment to check whether you would like some water.", 1, "1 minute"),
    # Category 6: Social and relationship wellbeing
    ("MS023", "social_wellbeing", "Connect with someone",
     "Reach out to a friend, family member or someone you trust today.", 5, "5 minutes"),
    ("MS024", "social_wellbeing", "Offer a kind gesture",
     "Do one small, thoughtful thing for someone today.", 2, "As convenient"),
    ("MS025", "social_wellbeing", "Ask for support",
     "If something is weighing on you, consider talking to someone you trust. You don't have to manage everything alone.", 5, "As needed"),
]

# Challenges. `plan` is one entry per day: (member-facing activity, microstep code or None).
CHALLENGES = [
    {
        "code": "CH001", "objective": "Introduce members to small daily wellbeing habits.", "area": "general_wellbeing", "title": "The 7-day wellbeing reset",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Wellbeing Reset",
        "intro": "Give yourself seven days to focus on your wellbeing. Each day, try one small activity to help you "
                 "build healthier habits. Remember, progress is more important than perfection.",
        "plan": [
            ("Take a few minutes to reflect on how you feel.", "MS002"),
            ("Take a short walk or enjoy some movement.", "MS011"),
            ("Make time for a relaxing activity.", "MS005"),
            ("Include vegetables in one meal.", "MS016"),
            ("Reach out to someone you care about.", "MS023"),
            ("Try a relaxing bedtime routine.", "MS006"),
            ("Reflect on what you enjoyed during the week.", "MS004"),
        ],
        "review_note": "",
    },
    {
        "code": "CH002", "objective": "Encourage healthier sleep routines.", "area": "sleep", "title": "Better sleep, better rest",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Sleep Wellbeing",
        "intro": "Small changes to your evening routine can help you create a more restful environment. Join this "
                 "seven-day challenge and explore habits that work for you.",
        "plan": [
            ("Reflect on your current sleep routine.", None),
            ("Try putting your phone aside before bedtime.", "MS007"),
            ("Make your sleeping environment more comfortable.", "MS008"),
            ("Choose a relaxing activity before bed.", "MS006"),
            ("Try keeping a consistent bedtime.", "MS009"),
            ("Avoid unnecessary distractions during your wind-down time.", None),
            ("Reflect on which habits you would like to continue.", None),
        ],
        "review_note": "Intended to encourage general sleep habits, not to treat insomnia or other sleep disorders.",
    },
    {
        "code": "CH003", "objective": "Encourage regular physical movement.", "area": "physical_activity", "title": "Move more, feel better",
        "difficulty": "easy to moderate", "duration_days": 7, "target_days": 4, "badge": "Active Lifestyle",
        "intro": "You don't need a gym membership to become more active. This challenge encourages you to find simple "
                 "ways to move more, using activities that suit your ability and lifestyle.",
        "plan": [
            ("Take a comfortable 10-minute walk or an accessible movement alternative.", "MS011"),
            ("Take a short movement break during your day.", "MS013"),
            ("Try some gentle stretching.", "MS012"),
            ("Choose an enjoyable physical activity.", "MS015"),
            ("Take another short walk or try an alternative movement activity.", "MS011"),
            ("Find an opportunity to move during your normal daily routine.", "MS014"),
            ("Reflect on which activities you enjoyed most.", None),
        ],
        "review_note": "All activities must have accessible alternatives. Members should not be encouraged to exercise "
                       "through pain, illness or significant discomfort.",
    },
    {
        "code": "CH004", "objective": "Encourage healthy ways to pause, reflect and manage everyday stress.", "area": "mental_wellbeing", "title": "Stress less, reset more",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Mindful Moments",
        "intro": "Life can get busy. Take seven days to make a little more space for yourself through simple "
                 "activities that encourage relaxation and self-awareness.",
        "plan": [
            ("Identify one thing that has been causing you stress.", "MS002"),
            ("Take a short, comfortable breathing break.", "MS001"),
            ("Step away from your usual routine for a few minutes.", "MS003"),
            ("Write down your thoughts or feelings.", "MS004"),
            ("Make time for something you enjoy.", "MS005"),
            ("Connect with someone you trust.", "MS023"),
            ("Reflect on which activities helped you feel more supported.", None),
        ],
        "review_note": "A general wellbeing challenge, not a mental-health treatment programme. Members experiencing "
                       "significant distress should be offered appropriate human or professional support.",
    },
    {
        "code": "CH005", "objective": "Encourage greater awareness of healthy eating habits.", "area": "nutrition", "title": "Healthier eating habits",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Healthy Eating",
        "intro": "Healthy eating doesn't have to be complicated or expensive. Explore small changes using foods that "
                 "are accessible and suitable for you.",
        "plan": [
            ("Reflect on the variety of foods you eat.", "MS020"),
            ("Include vegetables in one meal.", "MS016"),
            ("Include fruit if available and suitable for you.", "MS017"),
            ("Plan one balanced meal using locally available foods.", "MS018"),
            ("Take time to enjoy a meal without rushing.", "MS019"),
            ("Reflect on your usual eating routine.", "MS020"),
            ("Identify one healthy eating habit you would like to continue.", None),
        ],
        "review_note": "Avoid calorie restriction, weight-loss promises, food shaming and prescriptive diets. Must "
                       "accommodate medical and cultural dietary needs.",
    },
    {
        "code": "CH006", "objective": "Encourage supportive social connections and positive interactions.", "area": "social_wellbeing", "title": "Connect and thrive",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Connection and Community",
        "intro": "Positive connections can be an important part of wellbeing. This week, explore small ways to "
                 "connect with people around you.",
        "plan": [
            ("Reach out to a friend or family member.", "MS023"),
            ("Have a meaningful conversation with someone.", None),
            ("Offer someone a kind gesture.", "MS024"),
            ("Spend quality time with someone you enjoy being around.", None),
            ("Thank someone who has supported you.", "MS024"),
            ("Consider participating in a positive community activity.", None),
            ("Reflect on the connections that are important to you.", None),
        ],
        "review_note": "Do not assume that every member has safe or supportive relationships. Activities should be "
                       "optional and adaptable.",
    },
    {
        "code": "CH007", "objective": "Encourage healthy routines during the working day.", "area": "workplace_wellbeing", "title": "The healthier workday",
        "difficulty": "easy", "duration_days": 5, "target_days": 3, "badge": "Healthy Workplace",
        "intro": "Your wellbeing matters at work too. Try these simple activities to introduce more balance into "
                 "your working day.",
        "plan": [
            ("Take a short break away from your screen.", "MS003"),
            ("Move or stretch during a work break.", "MS013"),
            ("Take a moment to check how you are feeling.", "MS002"),
            ("Make time for a proper lunch break where possible.", "MS019"),
            ("Reflect on one small change that could make your workday healthier.", None),
        ],
        "review_note": "Activities should accommodate different working environments, shift patterns, job "
                       "responsibilities and physical abilities.",
    },
    {
        "code": "CH008", "objective": "Help members identify and work towards a personal wellbeing goal.", "area": "general_wellbeing", "title": "My personal wellbeing goals",
        "difficulty": "easy", "duration_days": 7, "target_days": 4, "badge": "Personal Growth",
        "intro": "Your wellbeing journey is personal. Spend seven days identifying one thing you would like to "
                 "improve and taking small steps towards it.",
        "plan": [
            ("Identify one area of your wellbeing you would like to improve.", None),
            ("Set one realistic and achievable goal.", None),
            ("Identify one small action that supports your goal.", None),
            ("Try your chosen action.", None),
            ("Reflect on what made the action easy or difficult.", None),
            ("Try the action again or adapt it.", None),
            ("Review your progress and decide what you would like to do next.", None),
        ],
        "review_note": "Completion criteria in the catalogue: the goal-setting exercise plus at least three supporting activities. The AI should help members choose realistic goals without suggesting that failure to complete "
                       "a goal represents a personal failing.",
    },
]

CATALOGUE_VERSION = "v1.0"
