"""
media/tv_content.py
===================
Universal TV content discovery catalog and search provider.
Provides searchable content across streaming services (Netflix, Prime Video,
Disney+, YouTube, Apple TV) and live TV channels for Fire TV Cube mode.
"""

from typing import List, Dict, Any, Optional

CHANNELS = [
    {"number": 1, "name": "BBC World News", "category": "News", "logo": "📰", "stream_genre": "Live Global News"},
    {"number": 2, "name": "CNN International", "category": "News", "logo": "🌐", "stream_genre": "Live Breaking News"},
    {"number": 3, "name": "ESPN Sports HD", "category": "Sports", "logo": "⚽", "stream_genre": "Live Football & NBA"},
    {"number": 4, "name": "National Geographic", "category": "Documentary", "logo": "🦁", "stream_genre": "Wildlife & Nature 4K"},
    {"number": 5, "name": "HBO Premiere", "category": "Movies", "logo": "🎬", "stream_genre": "Blockbuster Cinema"},
    {"number": 6, "name": "Discovery Channel", "category": "Science", "logo": "🔬", "stream_genre": "Science & Exploration"},
    {"number": 7, "name": "Cartoon Network", "category": "Kids", "logo": "🎨", "stream_genre": "Animation & Cartoons"},
    {"number": 8, "name": "MTV Music Hits", "category": "Music", "logo": "🎸", "stream_genre": "Non-Stop Music Videos"},
]

POPULAR_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "mov_1",
        "title": "Interstellar",
        "type": "Movie",
        "year": 2014,
        "rating": "8.7/10",
        "genre": "Sci-Fi / Adventure",
        "platform": "Prime Video",
        "platform_badge": "Prime",
        "director": "Christopher Nolan",
        "cast": "Matthew McConaughey, Anne Hathaway",
        "synopsis": "A team of explorers travel through a wormhole in space in an attempt to ensure humanity's survival.",
        "backdrop": "https://images.unsplash.com/photo-1451187580459-43490279c0fa?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Interstellar Theme Hans Zimmer",
    },
    {
        "id": "mov_2",
        "title": "Inception",
        "type": "Movie",
        "year": 2010,
        "rating": "8.8/10",
        "genre": "Action / Sci-Fi",
        "platform": "Netflix",
        "platform_badge": "Netflix",
        "director": "Christopher Nolan",
        "cast": "Leonardo DiCaprio, Joseph Gordon-Levitt",
        "synopsis": "A thief who steals corporate secrets through the use of dream-sharing technology is given the inverse task of planting an idea.",
        "backdrop": "https://images.unsplash.com/photo-1509198397868-475647b2a1e5?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Inception Time Hans Zimmer",
    },
    {
        "id": "mov_3",
        "title": "Stranger Things",
        "type": "Series",
        "year": 2022,
        "rating": "8.7/10",
        "genre": "Drama / Fantasy / Horror",
        "platform": "Netflix",
        "platform_badge": "Netflix",
        "director": "The Duffer Brothers",
        "cast": "Millie Bobby Brown, Finn Wolfhard",
        "synopsis": "When a young boy vanishes, a small town uncovers a mystery involving secret experiments, terrifying supernatural forces and one strange little girl.",
        "backdrop": "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Stranger Things Official Trailer",
    },
    {
        "id": "mov_4",
        "title": "The Dark Knight",
        "type": "Movie",
        "year": 2008,
        "rating": "9.0/10",
        "genre": "Action / Crime",
        "platform": "HBO Max",
        "platform_badge": "HBO",
        "director": "Christopher Nolan",
        "cast": "Christian Bale, Heath Ledger",
        "synopsis": "When the menace known as the Joker wreaks havoc and chaos on the people of Gotham, Batman must accept one of the greatest psychological tests of his ability to fight injustice.",
        "backdrop": "https://images.unsplash.com/photo-1509281373149-e957c6296406?w=800&auto=format&fit=crop&q=80",
        "yt_search": "The Dark Knight Trailer",
    },
    {
        "id": "mov_5",
        "title": "The Mandalorian",
        "type": "Series",
        "year": 2023,
        "rating": "8.6/10",
        "genre": "Action / Sci-Fi",
        "platform": "Disney+",
        "platform_badge": "Disney+",
        "director": "Jon Favreau",
        "cast": "Pedro Pascal, Carl Weathers",
        "synopsis": "The travels of a lone bounty hunter in the outer reaches of the galaxy, far from the authority of the New Republic.",
        "backdrop": "https://images.unsplash.com/photo-1579783902614-a3fb3927b675?w=800&auto=format&fit=crop&q=80",
        "yt_search": "The Mandalorian Theme",
    },
    {
        "id": "mov_6",
        "title": "Breaking Bad",
        "type": "Series",
        "year": 2013,
        "rating": "9.5/10",
        "genre": "Crime / Drama / Thriller",
        "platform": "Netflix",
        "platform_badge": "Netflix",
        "director": "Vince Gilligan",
        "cast": "Bryan Cranston, Aaron Paul",
        "synopsis": "A chemistry teacher diagnosed with inoperable lung cancer turns to manufacturing and selling methamphetamine with a former student.",
        "backdrop": "https://images.unsplash.com/photo-1534447677768-be436bb09401?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Breaking Bad Theme",
    },
    {
        "id": "mov_7",
        "title": "The Lord of the Rings: The Rings of Power",
        "type": "Series",
        "year": 2024,
        "rating": "7.0/10",
        "genre": "Action / Adventure / Fantasy",
        "platform": "Prime Video",
        "platform_badge": "Prime",
        "director": "J.D. Payne, Patrick McKay",
        "cast": "Morfydd Clark, Ismael Cruz Cordova",
        "synopsis": "Epic drama set thousands of years before the events of J.R.R. Tolkien's 'The Hobbit' and 'The Lord of the Rings'.",
        "backdrop": "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Rings of Power Trailer",
    },
    {
        "id": "mov_8",
        "title": "Oppenheimer",
        "type": "Movie",
        "year": 2023,
        "rating": "8.9/10",
        "genre": "Biography / Drama / History",
        "platform": "Universal / Prime",
        "platform_badge": "Prime",
        "director": "Christopher Nolan",
        "cast": "Cillian Murphy, Emily Blunt, Robert Downey Jr.",
        "synopsis": "The story of American scientist J. Robert Oppenheimer and his role in the development of the atomic bomb.",
        "backdrop": "https://images.unsplash.com/photo-1446776811953-b23d57bd21aa?w=800&auto=format&fit=crop&q=80",
        "yt_search": "Oppenheimer Can You Hear The Music",
    },
]


def get_channels() -> List[Dict[str, Any]]:
    """Return all live TV channels."""
    return list(CHANNELS)


def find_channel(query: str) -> Optional[Dict[str, Any]]:
    """Find channel by number or name."""
    query_clean = str(query).strip().lower()
    for ch in CHANNELS:
        if str(ch["number"]) == query_clean:
            return ch
        if query_clean in ch["name"].lower() or query_clean in ch["category"].lower():
            return ch
    return None


def get_popular_content(limit: int = 6) -> List[Dict[str, Any]]:
    """Return popular movies and shows."""
    return POPULAR_CATALOG[:limit]


def search_tv_content(query: str) -> List[Dict[str, Any]]:
    """
    Search TV catalog by title, genre, actor, or platform.
    Returns matched results with streaming info.
    """
    if not query:
        return get_popular_content()

    tokens = [t.strip().lower() for t in query.split() if t.strip()]
    results = []

    for item in POPULAR_CATALOG:
        match_score = 0
        searchable_text = f"{item['title']} {item['genre']} {item['director']} {item['cast']} {item['platform']} {item['synopsis']}".lower()

        for token in tokens:
            if token in item["title"].lower():
                match_score += 3
            elif token in item["genre"].lower():
                match_score += 2
            elif token in searchable_text:
                match_score += 1

        if match_score > 0:
            results.append((match_score, item))

    results.sort(key=lambda x: x[0], reverse=True)
    return [r[1] for r in results]
