from bot.analysis.espn_context import league_path, name_score, summarize


def test_league_path():
    assert league_path("НХЛ. Регулярный сезон") == "hockey/nhl"
    assert league_path("НБА. Регулярный сезон") == "basketball/nba"
    assert league_path("Англия. Премьер-Лига") == "soccer/eng.1"
    assert league_path("Лига Чемпионов УЕФА. Общий этап") == "soccer/uefa.champions"
    assert league_path("Фонбет КХЛ. Регулярный сезон") is None


def test_russian_names_match_espn_teams():
    pelicans = {"displayName": "New Orleans Pelicans", "location": "New Orleans", "name": "Pelicans", "abbreviation": "NO"}
    warriors = {"displayName": "Golden State Warriors", "location": "Golden State", "name": "Warriors", "abbreviation": "GS"}
    avs = {"displayName": "Colorado Avalanche", "location": "Colorado", "name": "Avalanche", "abbreviation": "COL"}
    assert name_score("Нью-Орлеан", pelicans) >= 0.55
    assert name_score("Голден Стэйт", warriors) >= 0.55
    assert name_score("Колорадо", avs) >= 0.55
    assert name_score("Колорадо", pelicans) < 0.55


def test_summarize_injuries_and_predictor():
    data = {
        "header": {"competitions": [{"competitors": [
            {"homeAway": "home", "team": {"displayName": "A"}, "record": [{"summary": "10-5"}]},
            {"homeAway": "away", "team": {"displayName": "B"}}]}]},
        "predictor": {"homeTeam": {"gameProjection": "61.2"}, "awayTeam": {"gameProjection": "38.8"}},
        "injuries": [{"team": {"displayName": "A"}, "injuries": [
            {"athlete": {"displayName": "John Doe", "position": {"abbreviation": "G"}}, "status": "Out",
             "details": {"type": "Knee", "returnDate": "2026-12-20"}}]}],
    }
    text = summarize(data)
    assert "A (хозяева, 10-5)" in text and "61.2%" in text
    assert "John Doe (G) — Out, Knee" in text
