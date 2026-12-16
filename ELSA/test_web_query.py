"""Offline tests for universal public-web query understanding and planning."""
from search.web_query import understand_web_query, requested_site, research_queries
from conversation.normalize import expand_english_slang, routing_text
from tools import web_tools as web


def test_english_chat_shorthand_is_expanded_for_understanding_only():
    assert expand_english_slang("u r awesome lol") == "you are awesome laugh out loud"
    assert expand_english_slang("r u ready rn?") == "are you ready right now?"
    assert expand_english_slang("ur phone is here") == "your phone is here"
    assert expand_english_slang("ur amazing") == "you're amazing"
    assert expand_english_slang("idk tbh, pls lmk asap") == "I don't know to be honest, please let me know as soon as possible"
    assert expand_english_slang("gonna wanna gotta kinda") == "going to want to got to kind of"
    assert routing_text("u r awesome lol") == "you are awesome laugh out loud"

    # Code, paths, URLs, file names and capital single-letter identifiers are
    # not rewritten as chat slang.
    protected = "Use \x60u r\x60 in ~/u/r.txt and https://example.com/u; R&D uses U.S. rules."
    assert expand_english_slang(protected) == protected


def test_abbreviated_english_news_questions_keep_their_actual_topic():
    request = "can u tell me latest news about AI rn"
    plan = understand_web_query(request)
    assert plan.should_search
    assert plan.intent == "news"
    assert plan.subject == "AI"
    assert plan.search_query == "AI latest news today"
    route = web.direct_web_request(request)
    assert route and route["tool"] == "web_search"


def test_person_questions_route_without_a_site_or_search_command():
    plan = understand_web_query("Who is Robert Downey Jr?")
    assert plan.should_search
    assert plan.intent == "person"
    assert plan.subject == "Robert Downey Jr"
    assert plan.search_query == "Robert Downey Jr biography career notable works"
    route = web.direct_web_request("Who is Robert Downey Jr?")
    assert route and route["tool"] == "web_search"
    assert route["arguments"]["site"] == ""


def test_persian_person_question_and_honorific_are_understood():
    plan = understand_web_query("سلطان رابرت داونی جونیور کی هست؟")
    assert plan.should_search
    assert plan.intent == "person"
    assert plan.subject == "رابرت داونی جونیور"
    assert "زندگی نامه" in plan.search_query


def test_about_and_definition_questions_are_general_not_site_specific():
    about = understand_web_query("Tell me about quantum computing")
    assert about.should_search and about.intent == "about"
    polite = understand_web_query("Can you tell me about quantum computing?")
    assert polite.should_search and polite.intent == "about"
    assert about.search_query == "quantum computing overview background facts"
    definition = understand_web_query("What is photosynthesis?")
    assert definition.should_search and definition.intent == "definition"
    assert definition.search_query == "photosynthesis definition overview"
    persian = understand_web_query("هوش مصنوعی چیست؟")
    assert persian.should_search and persian.intent == "definition"


def test_rankings_detect_metric_and_scope_without_hardcoded_film_names():
    movies = understand_web_query("What are the highest-grossing films in the world of all time?")
    assert movies.should_search and movies.intent == "ranking"
    assert movies.ranking_metric == "revenue"
    assert movies.time_scope == "all_time"
    assert "worldwide box office gross" in movies.search_query
    assert "definition overview" not in movies.search_query
    series = understand_web_query("پرفروش ترین سریال های جهان کدامند؟")
    assert series.should_search and series.intent == "ranking"
    assert series.ranking_metric == "revenue"
    assert "درآمد سریال ها" in series.search_query
    current = understand_web_query("What are the newest films and TV series worldwide?")
    assert current.search_query == "newest films and TV series worldwide"
    assert "definition overview" not in current.search_query
    sales = understand_web_query("What are the best-selling smartphones this year?")
    assert sales.ranking_metric == "sales"
    assert "sales ranking units sold" in sales.search_query
    popular = understand_web_query("What are the most popular AI tools?")
    assert popular.should_search and popular.ranking_metric == "popularity"


def test_current_topics_and_explicit_arbitrary_site_restrictions():
    current = understand_web_query("What are the newest films and TV series worldwide?")
    assert current.should_search and current.intent == "current"
    assert current.time_scope == "current"
    assert requested_site("Tell me about Interstellar in IMDb") == "imdb.com"
    imdb = understand_web_query("Tell me about Interstellar in IMDb")
    assert imdb.should_search and imdb.site == "imdb.com"
    arbitrary = understand_web_query("Latest AI papers on arxiv.org")
    assert arbitrary.should_search and arbitrary.site == "arxiv.org"
    nav = web.direct_web_request("Go to IMDb and search Avengers Doomsday")
    assert nav and nav["arguments"]["site"] == "imdb.com"
    nav_domain = web.direct_web_request("Visit arxiv.org and search latest AI papers")
    assert nav_domain and nav_domain["arguments"]["site"] == "arxiv.org"


def test_query_planner_does_not_route_personal_or_weather_questions():
    for value in (
        "Who is my manager?", "Who is my current manager?", "Who is your creator?",
        "Tell me about my doctor", "What is this error?", "What is the weather in Berlin?",
        "What media is playing right now?", "What is playing right now?",
        "Show me the text files in the current folder", "What are the latest files?",
    ):
        plan = understand_web_query(value)
        assert not plan.should_search, (value, plan)
    assert web.direct_web_request("Who is my manager?") is None
    assert web.direct_web_request("What media is playing right now?") is None
    assert web.direct_web_request("Show me the text files in the current folder") is None
    assert not web.web_candidate("Who is my manager?")


def test_ranking_and_person_routes_are_not_tied_to_movie_titles():
    for value in (
        "Who is Ada Lovelace?", "Tell me about the history of the internet",
        "Top 10 universities in Europe", "What are the best-selling smartphones this year?",
    ):
        route = web.direct_web_request(value)
        assert route and route["tool"] == "web_search", value


def test_latest_news_requests_extract_the_subject_in_english_and_persian():
    football_request = "Search the web: what are latest news about football"
    football = understand_web_query(football_request)
    assert football.should_search
    assert football.intent == "news"
    assert football.subject == "football"
    assert football.search_query == "football latest news today"
    assert football.time_scope == "current"
    football_queries = research_queries(football_request, mode="smart")
    assert football_queries[0] == "football latest news today"
    assert "announced report" in football_queries[1] and "official announcements" not in football_queries[1]

    film_request = "Search the web: میتونی راجب جدیدترین اخبار فیلم و سریال بهم بگی؟"
    films = understand_web_query(film_request)
    assert films.should_search
    assert films.intent == "news"
    assert films.subject == "فیلم و سریال"
    assert films.search_query == "فیلم و سریال آخرین اخبار امروز"
    assert films.language == "fa"
    film_queries = research_queries(film_request, mode="smart")
    assert film_queries[0] == films.search_query
    assert "گزارش خبری" in film_queries[1] and "اطلاعیه های رسمی" not in film_queries[1]

    natural_persian = "میتونی راجب جدیدترین اخبار فیلم و سریال بهم بگی؟"
    route = web.direct_web_request(natural_persian)
    assert route and route["tool"] == "web_search"


def test_multi_query_planning_is_bounded_and_intent_aware():
    person = research_queries("Who is Robert Downey Jr?", mode="smart")
    assert len(person) == 2 and person[0] == "Robert Downey Jr biography career notable works"
    assert "official biography career timeline" in person[1]
    deep = research_queries("Who is Robert Downey Jr?", mode="deep")
    assert len(deep) == 3 and "notable works awards interviews" in deep[2]
    assert len(research_queries("Who is Robert Downey Jr?", mode="quick")) == 1
    definition = research_queries("What is quantum computing?", mode="smart")
    assert len(definition) == 2 and "how it works applications examples" in definition[1]
    ranking = research_queries("What are the highest-grossing films of all time?", mode="deep")
    assert len(ranking) == 3 and "ranking methodology data sources" in ranking[1]
    assert "historical statistics" in ranking[2]
    site = research_queries("Tell me about Interstellar in IMDb", mode="smart")
    assert len(site) == 2 and all("site:" not in item for item in site)


def test_bare_pronoun_subjects_are_not_web_searches():
    for text in ("تعدادشون رو بگو", "tell me about them", "tell me about those"):
        assert understand_web_query(text).should_search is False, text
    assert understand_web_query("tell me about Python").should_search is True


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("Universal web query tests passed")
