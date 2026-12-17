"""Append 200 curated books and 50 moods to the existing PostgreSQL catalog."""

from __future__ import annotations

import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.database import initialize_search_schema


MOODS = [
    "Adventurous", "Ambitious", "Bittersweet", "Calm", "Celebratory",
    "Challenging", "Charming", "Comforting", "Contemplative", "Cozy",
    "Courageous", "Curious", "Dark", "Dazzling", "Dreamlike", "Eerie",
    "Empowering", "Enchanting", "Epic", "Hopeful", "Humorous", "Inspiring",
    "Intense", "Joyful", "Lively", "Longing", "Magical", "Melancholic",
    "Mysterious", "Nostalgic", "Optimistic", "Peaceful", "Perilous",
    "Philosophical", "Playful", "Romantic", "Satirical", "Scary", "Serene",
    "Somber", "Soulful", "Suspenseful", "Tense", "Tender",
    "Thought-provoking", "Thrilling", "Uplifting", "Whimsical", "Wistful",
    "Wonder-filled",
]

MOOD_BACKUPS = [
    "Astonished", "Bold", "Cathartic", "Ecstatic", "Fascinated", "Fierce",
    "Gritty", "Haunting", "Irreverent", "Meditative", "Mournful", "Radiant",
    "Restless", "Rousing", "Spine-chilling", "Tranquil", "Uncanny", "Victorious",
    "Yearning", "Zestful",
]

MOOD_ALIASES = {
    "Awe-inspiring": "Wonder-filled",
    "Creepy": "Scary",
    "Darkly comic": "Humorous",
    "Defiant": "Courageous",
    "Dread-filled": "Dark",
    "Enchanted": "Enchanting",
    "Gothic": "Eerie",
    "Heartwarming": "Uplifting",
    "Intriguing": "Curious",
    "Rebellious": "Courageous",
    "Reflective": "Contemplative",
    "Stormy": "Tense",
    "Surreal": "Dreamlike",
    "Unsettling": "Eerie",
    "Witty": "Playful",
}

# title, author, genre, mood, keywords. Tags describe broad themes and reading
# atmosphere; no plot details or bibliographic facts are generated here.
BOOKS = [
    # Fantasy
    ("A Game of Thrones", "George R. R. Martin", "Fantasy", "Epic", ("dragons", "political intrigue")),
    ("A Clash of Kings", "George R. R. Martin", "Fantasy", "Tense", ("power struggle", "war")),
    ("A Storm of Swords", "George R. R. Martin", "Fantasy", "Thrilling", ("betrayal", "war")),
    ("A Feast for Crows", "George R. R. Martin", "Fantasy", "Dark", ("political intrigue", "survival")),
    ("A Dance with Dragons", "George R. R. Martin", "Fantasy", "Epic", ("dragons", "power struggle")),
    ("The Eye of the World", "Robert Jordan", "Fantasy", "Adventurous", ("prophecy", "journey")),
    ("The Great Hunt", "Robert Jordan", "Fantasy", "Perilous", ("quest", "magic")),
    ("The Dragon Reborn", "Robert Jordan", "Fantasy", "Hopeful", ("prophecy", "destiny")),
    ("The Shadow Rising", "Robert Jordan", "Fantasy", "Mysterious", ("ancient history", "magic")),
    ("The Fires of Heaven", "Robert Jordan", "Fantasy", "Intense", ("war", "magic")),
    ("The Blade Itself", "Joe Abercrombie", "Fantasy", "Dark", ("antiheroes", "political intrigue")),
    ("Before They Are Hanged", "Joe Abercrombie", "Fantasy", "Perilous", ("quest", "war")),
    ("Last Argument of Kings", "Joe Abercrombie", "Fantasy", "Somber", ("power struggle", "betrayal")),
    ("The Fifth Season", "N. K. Jemisin", "Fantasy", "Thought-provoking", ("climate", "survival")),
    ("The Obelisk Gate", "N. K. Jemisin", "Fantasy", "Intense", ("family", "magic")),
    ("The Stone Sky", "N. K. Jemisin", "Fantasy", "Epic", ("survival", "destiny")),
    ("The Priory of the Orange Tree", "Samantha Shannon", "Fantasy", "Empowering", ("dragons", "female protagonists")),
    ("The Poppy War", "R. F. Kuang", "Fantasy", "Tense", ("war", "mythology")),
    ("The Dragon Republic", "R. F. Kuang", "Fantasy", "Somber", ("war", "political intrigue")),
    ("The Burning God", "R. F. Kuang", "Fantasy", "Intense", ("power", "war")),
    ("The Bear and the Nightingale", "Katherine Arden", "Fantasy", "Enchanted", ("folklore", "winter")),
    ("The Girl in the Tower", "Katherine Arden", "Fantasy", "Adventurous", ("folklore", "journey")),
    ("The Winter of the Witch", "Katherine Arden", "Fantasy", "Courageous", ("folklore", "magic")),
    ("Jonathan Strange & Mr Norrell", "Susanna Clarke", "Fantasy", "Whimsical", ("historical magic", "rivalry")),
    ("The Ocean at the End of the Lane", "Neil Gaiman", "Fantasy", "Dreamlike", ("childhood", "memory")),

    # Mystery and crime
    ("The No. 1 Ladies' Detective Agency", "Alexander McCall Smith", "Mystery", "Charming", ("community", "investigation")),
    ("The Kalahari Typing School for Men", "Alexander McCall Smith", "Mystery", "Cozy", ("community", "amateur sleuth")),
    ("The Sweetness at the Bottom of the Pie", "Alan Bradley", "Mystery", "Curious", ("amateur sleuth", "chemistry")),
    ("The Weed That Strings the Hangman's Bag", "Alan Bradley", "Mystery", "Playful", ("amateur sleuth", "village life")),
    ("The Caves of Steel", "Isaac Asimov", "Mystery", "Thought-provoking", ("robot detective", "future city")),
    ("The Yiddish Policemen's Union", "Michael Chabon", "Mystery", "Melancholic", ("alternate history", "investigation")),
    ("The City & the City", "China Miéville", "Mystery", "Mysterious", ("surreal city", "investigation")),
    ("The Ink Black Heart", "Robert Galbraith", "Mystery", "Suspenseful", ("private detective", "online culture")),
    ("The Silkworm", "Robert Galbraith", "Mystery", "Dark", ("literary mystery", "crime")),
    ("Career of Evil", "Robert Galbraith", "Mystery", "Tense", ("serial crime", "private detective")),
    ("The Likeness", "Tana French", "Mystery", "Eerie", ("undercover", "identity")),
    ("The Secret Place", "Tana French", "Mystery", "Mysterious", ("school", "friendship")),
    ("The Trespasser", "Tana French", "Mystery", "Intense", ("detective", "secrets")),
    ("The Reversal", "Michael Connelly", "Mystery", "Tense", ("courtroom", "investigation")),
    ("The Poet", "Michael Connelly", "Mystery", "Thrilling", ("journalism", "serial crime")),
    ("The Black Echo", "Michael Connelly", "Mystery", "Dark", ("detective", "Los Angeles")),
    ("The Bat", "Jo Nesbø", "Mystery", "Somber", ("detective", "international crime")),
    ("The Redbreast", "Jo Nesbø", "Mystery", "Suspenseful", ("political history", "detective")),
    ("The Leopard", "Jo Nesbø", "Mystery", "Thrilling", ("serial crime", "detective")),
    ("The Word Is Murder", "Anthony Horowitz", "Mystery", "Playful", ("author detective", "puzzle")),
    ("The Sentence Is Death", "Anthony Horowitz", "Mystery", "Curious", ("author detective", "puzzle")),
    ("We Solve Murders", "Richard Osman", "Mystery", "Playful", ("cozy mystery", "private investigator")),
    ("The Crossing", "Michael Connelly", "Mystery", "Suspenseful", ("detective", "justice")),
    ("The Cuckoo's Calling", "Robert Galbraith", "Mystery", "Curious", ("private detective", "celebrity")),
    ("The Moonstone", "Wilkie Collins", "Mystery", "Mysterious", ("classic mystery", "heirloom")),

    # Science fiction
    ("The Dispossessed", "Ursula K. Le Guin", "Science Fiction", "Philosophical", ("society", "utopia")),
    ("The Lathe of Heaven", "Ursula K. Le Guin", "Science Fiction", "Dreamlike", ("dreams", "reality")),
    ("The Word for World Is Forest", "Ursula K. Le Guin", "Science Fiction", "Thought-provoking", ("ecology", "colonialism")),
    ("The Forever War", "Joe Haldeman", "Science Fiction", "Somber", ("war", "time dilation")),
    ("Old Man's War", "John Scalzi", "Science Fiction", "Humorous", ("military science fiction", "identity")),
    ("The Collapsing Empire", "John Scalzi", "Science Fiction", "Lively", ("space politics", "empire")),
    ("A Memory Called Empire", "Arkady Martine", "Science Fiction", "Intriguing", ("empire", "diplomacy")),
    ("A Desolation Called Peace", "Arkady Martine", "Science Fiction", "Tense", ("first contact", "diplomacy")),
    ("Ancillary Sword", "Ann Leckie", "Science Fiction", "Contemplative", ("artificial intelligence", "empire")),
    ("Ancillary Mercy", "Ann Leckie", "Science Fiction", "Hopeful", ("artificial intelligence", "justice")),
    ("The Fifth Head of Cerberus", "Gene Wolfe", "Science Fiction", "Mysterious", ("identity", "colonialism")),
    ("The Moon Is a Harsh Mistress", "Robert A. Heinlein", "Science Fiction", "Rebellious", ("lunar colony", "revolution")),
    ("Childhood's End", "Arthur C. Clarke", "Science Fiction", "Awe-inspiring", ("first contact", "humanity")),
    ("Rendezvous with Rama", "Arthur C. Clarke", "Science Fiction", "Wonder-filled", ("space exploration", "mystery")),
    ("Contact", "Carl Sagan", "Science Fiction", "Hopeful", ("first contact", "science")),
    ("The Three-Body Problem", "Cixin Liu", "Science Fiction", "Dread-filled", ("first contact", "physics")),
    ("The Paper Menagerie and Other Stories", "Ken Liu", "Science Fiction", "Tender", ("family", "technology")),
    ("The Long Earth", "Terry Pratchett and Stephen Baxter", "Science Fiction", "Adventurous", ("parallel worlds", "exploration")),
    ("The Calculating Stars", "Mary Robinette Kowal", "Science Fiction", "Empowering", ("spaceflight", "women in science")),
    ("The Fated Sky", "Mary Robinette Kowal", "Science Fiction", "Courageous", ("spaceflight", "exploration")),
    ("To Be Taught, If Fortunate", "Becky Chambers", "Science Fiction", "Serene", ("space exploration", "ecology")),
    ("Record of a Spaceborn Few", "Becky Chambers", "Science Fiction", "Soulful", ("community", "belonging")),
    ("The Mountain in the Sea", "Ray Nayler", "Science Fiction", "Contemplative", ("consciousness", "ocean")),
    ("The Ministry of Time", "Kaliane Bradley", "Science Fiction", "Playful", ("time travel", "romance")),
    ("Sea of Tranquility", "Emily St. John Mandel", "Science Fiction", "Wistful", ("time travel", "art")),

    # Romance
    ("Pride and Prejudice", "Jane Austen", "Romance", "Witty", ("social class", "second chances")),
    ("Persuasion", "Jane Austen", "Romance", "Wistful", ("second chances", "longing")),
    ("Jane Eyre", "Charlotte Brontë", "Romance", "Gothic", ("independence", "secrets")),
    ("Wuthering Heights", "Emily Brontë", "Romance", "Stormy", ("obsession", "revenge")),
    ("The Flatshare", "Beth O'Leary", "Romance", "Charming", ("roommates", "fresh start")),
    ("The Kiss Quotient", "Helen Hoang", "Romance", "Tender", ("neurodiversity", "first love")),
    ("Red, White & Royal Blue", "Casey McQuiston", "Romance", "Joyful", ("politics", "secret relationship")),
    ("One Last Stop", "Casey McQuiston", "Romance", "Dreamlike", ("time travel", "found family")),
    ("Book Lovers", "Emily Henry", "Romance", "Witty", ("book industry", "rivals to lovers")),
    ("Beach Read", "Emily Henry", "Romance", "Bittersweet", ("writers", "creative life")),
    ("People We Meet on Vacation", "Emily Henry", "Romance", "Longing", ("travel", "friends to lovers")),
    ("The Love Hypothesis", "Ali Hazelwood", "Romance", "Playful", ("academia", "fake dating")),
    ("Love, Theoretically", "Ali Hazelwood", "Romance", "Lively", ("academia", "rivals to lovers")),
    ("The Hating Game", "Sally Thorne", "Romance", "Humorous", ("workplace", "rivals to lovers")),
    ("The Seven Year Slip", "Ashley Poston", "Romance", "Magical", ("time travel", "grief")),
    ("The Very Secret Society of Irregular Witches", "Sangu Mandanna", "Romance", "Cozy", ("witches", "found family")),
    ("The Undertaking of Hart and Mercy", "Megan Bannen", "Romance", "Whimsical", ("letters", "fantasy romance")),
    ("The Princess Bride", "William Goldman", "Romance", "Playful", ("adventure", "true love")),
    ("The Time Traveler's Wife", "Audrey Niffenegger", "Romance", "Melancholic", ("time travel", "devotion")),
    ("The Bridges of Madison County", "Robert James Waller", "Romance", "Bittersweet", ("choice", "lasting love")),
    ("The Blue Castle", "L. M. Montgomery", "Romance", "Hopeful", ("self-discovery", "new beginning")),
    ("The Rosie Project", "Graeme Simsion", "Romance", "Humorous", ("neurodiversity", "dating")),
    ("The Duke and I", "Julia Quinn", "Romance", "Charming", ("regency", "fake courtship")),
    ("The Viscount Who Loved Me", "Julia Quinn", "Romance", "Lively", ("regency", "rivals to lovers")),
    ("The Wedding Date", "Jasmine Guillory", "Romance", "Joyful", ("fake dating", "modern love")),

    # Historical fiction
    ("The Nightingale", "Kristin Hannah", "Historical Fiction", "Courageous", ("World War II", "sisterhood")),
    ("The Alice Network", "Kate Quinn", "Historical Fiction", "Thrilling", ("World War I", "spies")),
    ("The Rose Code", "Kate Quinn", "Historical Fiction", "Intriguing", ("codebreaking", "friendship")),
    ("The Book of Longings", "Sue Monk Kidd", "Historical Fiction", "Soulful", ("ancient history", "women's voices")),
    ("The Pillars of the Earth", "Ken Follett", "Historical Fiction", "Epic", ("medieval", "cathedral")),
    ("World Without End", "Ken Follett", "Historical Fiction", "Ambitious", ("medieval", "community")),
    ("A Column of Fire", "Ken Follett", "Historical Fiction", "Tense", ("religious conflict", "espionage")),
    ("The Other Boleyn Girl", "Philippa Gregory", "Historical Fiction", "Intriguing", ("Tudor court", "ambition")),
    ("The White Queen", "Philippa Gregory", "Historical Fiction", "Mysterious", ("Wars of the Roses", "royalty")),
    ("The Red Tent", "Anita Diamant", "Historical Fiction", "Reflective", ("ancient world", "women's voices")),
    ("The Book of Lost Names", "Kristin Harmel", "Historical Fiction", "Hopeful", ("World War II", "resistance")),
    ("The Tattooist of Auschwitz", "Heather Morris", "Historical Fiction", "Somber", ("Holocaust", "survival")),
    ("The Paris Library", "Janet Skeslien Charles", "Historical Fiction", "Tender", ("World War II", "libraries")),
    ("The Guernsey Literary and Potato Peel Pie Society", "Mary Ann Shaffer and Annie Barrows", "Historical Fiction", "Charming", ("letters", "community")),
    ("The Miniaturist", "Jessie Burton", "Historical Fiction", "Eerie", ("Dutch Golden Age", "secrets")),
    ("The Essex Serpent", "Sarah Perry", "Historical Fiction", "Mysterious", ("Victorian era", "folklore")),
    ("The Luminaries", "Eleanor Catton", "Historical Fiction", "Intriguing", ("gold rush", "astrology")),
    ("The Underground Railroad", "Colson Whitehead", "Historical Fiction", "Tense", ("slavery", "freedom")),
    ("The Nickel Boys", "Colson Whitehead", "Historical Fiction", "Somber", ("injustice", "friendship")),
    ("The Color Purple", "Alice Walker", "Historical Fiction", "Empowering", ("sisterhood", "resilience")),
    ("The Mountains Sing", "Nguyễn Phan Quế Mai", "Historical Fiction", "Bittersweet", ("Vietnam", "family")),
    ("Pachinko", "Min Jin Lee", "Historical Fiction", "Epic", ("Korean diaspora", "family")),
    ("The Island of Sea Women", "Lisa See", "Historical Fiction", "Soulful", ("Jeju Island", "friendship")),
    ("The Tea Girl of Hummingbird Lane", "Lisa See", "Historical Fiction", "Tender", ("adoption", "cultural identity")),
    ("The Four Winds", "Kristin Hannah", "Historical Fiction", "Perilous", ("Great Depression", "resilience")),

    # Horror and gothic fiction
    ("The Haunting of Hill House", "Shirley Jackson", "Horror", "Eerie", ("haunted house", "psychological horror")),
    ("We Have Always Lived in the Castle", "Shirley Jackson", "Horror", "Unsettling", ("family secrets", "isolation")),
    ("The Shining", "Stephen King", "Horror", "Scary", ("haunted hotel", "addiction")),
    ("Misery", "Stephen King", "Horror", "Tense", ("captivity", "obsession")),
    ("Pet Sematary", "Stephen King", "Horror", "Somber", ("grief", "resurrection")),
    ("Carrie", "Stephen King", "Horror", "Intense", ("bullying", "telekinesis")),
    ("The Silence of the Lambs", "Thomas Harris", "Horror", "Thrilling", ("serial crime", "psychological suspense")),
    ("Interview with the Vampire", "Anne Rice", "Horror", "Melancholic", ("vampires", "immortality")),
    ("The Vampire Lestat", "Anne Rice", "Horror", "Dazzling", ("vampires", "identity")),
    ("The Little Stranger", "Sarah Waters", "Horror", "Eerie", ("haunted house", "class tension")),
    ("The Turn of the Screw", "Henry James", "Horror", "Mysterious", ("ghosts", "unreliable narrator")),
    ("The Woman in Black", "Susan Hill", "Horror", "Scary", ("ghosts", "revenge")),
    ("The Historian", "Elizabeth Kostova", "Horror", "Mysterious", ("Dracula", "archives")),
    ("Mexican Gothic", "Silvia Moreno-Garcia", "Horror", "Gothic", ("haunted house", "family secrets")),
    ("The Only Good Indians", "Stephen Graham Jones", "Horror", "Tense", ("revenge", "indigenous culture")),
    ("The Cabin at the End of the World", "Paul Tremblay", "Horror", "Dread-filled", ("apocalypse", "family")),
    ("The Fisherman", "John Langan", "Horror", "Eerie", ("cosmic horror", "grief")),
    ("The Southern Book Club's Guide to Slaying Vampires", "Grady Hendrix", "Horror", "Darkly comic", ("vampires", "suburbia")),
    ("My Best Friend's Exorcism", "Grady Hendrix", "Horror", "Playful", ("demons", "friendship")),
    ("The Twisted Ones", "T. Kingfisher", "Horror", "Unsettling", ("folk horror", "woods")),
    ("The Hollow Places", "T. Kingfisher", "Horror", "Eerie", ("parallel worlds", "cosmic horror")),
    ("The Graveyard Book", "Neil Gaiman", "Horror", "Whimsical", ("ghosts", "coming of age")),
    ("Coraline", "Neil Gaiman", "Horror", "Creepy", ("other world", "courage")),
    ("The Ruins", "Scott Smith", "Horror", "Perilous", ("survival", "jungle")),
    ("Bird Box", "Josh Malerman", "Horror", "Suspenseful", ("apocalypse", "survival")),

    # Literary fiction
    ("The Remains of the Day", "Kazuo Ishiguro", "Literary Fiction", "Wistful", ("memory", "duty")),
    ("Never Let Me Go", "Kazuo Ishiguro", "Literary Fiction", "Melancholic", ("friendship", "humanity")),
    ("Klara and the Sun", "Kazuo Ishiguro", "Literary Fiction", "Tender", ("artificial intelligence", "love")),
    ("A Little Life", "Hanya Yanagihara", "Literary Fiction", "Somber", ("friendship", "trauma")),
    ("The Goldfinch", "Donna Tartt", "Literary Fiction", "Melancholic", ("art", "loss")),
    ("The Secret History", "Donna Tartt", "Literary Fiction", "Dark", ("academia", "obsession")),
    ("The Amazing Adventures of Kavalier & Clay", "Michael Chabon", "Literary Fiction", "Uplifting", ("comics", "friendship")),
    ("A Visit from the Goon Squad", "Jennifer Egan", "Literary Fiction", "Reflective", ("music", "time")),
    ("The Brief Wondrous Life of Oscar Wao", "Junot Díaz", "Literary Fiction", "Bittersweet", ("family", "diaspora")),
    ("The Overstory", "Richard Powers", "Literary Fiction", "Awe-inspiring", ("trees", "environment")),
    ("The Amazing Adventures of Kavalier & Clay", "Michael Chabon", "Literary Fiction", "Adventurous", ("comics", "creativity")),
    ("The Corrections", "Jonathan Franzen", "Literary Fiction", "Satirical", ("family", "midlife")),
    ("Atonement", "Ian McEwan", "Literary Fiction", "Somber", ("guilt", "war")),
    ("The English Patient", "Michael Ondaatje", "Literary Fiction", "Romantic", ("war", "memory")),
    ("White Teeth", "Zadie Smith", "Literary Fiction", "Lively", ("multiculturalism", "family")),
    ("The Namesake", "Jhumpa Lahiri", "Literary Fiction", "Reflective", ("immigration", "identity")),
    ("Interpreter of Maladies", "Jhumpa Lahiri", "Literary Fiction", "Tender", ("relationships", "belonging")),
    ("The God of Small Things", "Arundhati Roy", "Literary Fiction", "Wistful", ("family", "social class")),
    ("The Unbearable Lightness of Being", "Milan Kundera", "Literary Fiction", "Philosophical", ("freedom", "relationships")),
    ("The Shadow of the Wind", "Carlos Ruiz Zafón", "Literary Fiction", "Mysterious", ("books", "Barcelona")),
    ("The Master and Margarita", "Mikhail Bulgakov", "Literary Fiction", "Satirical", ("devil", "Moscow")),
    ("The Wind-Up Bird Chronicle", "Haruki Murakami", "Literary Fiction", "Surreal", ("memory", "mystery")),
    ("Kafka on the Shore", "Haruki Murakami", "Literary Fiction", "Dreamlike", ("fate", "surrealism")),
    ("The Elegance of the Hedgehog", "Muriel Barbery", "Literary Fiction", "Contemplative", ("philosophy", "unlikely friendship")),
    ("The Book of Form and Emptiness", "Ruth Ozeki", "Literary Fiction", "Thought-provoking", ("books", "grief")),

    # Contemporary fiction
    ("The Guncle", "Steven Rowley", "Contemporary Fiction", "Heartwarming", ("family", "grief")),
    ("Remarkably Bright Creatures", "Shelby Van Pelt", "Contemporary Fiction", "Hopeful", ("octopus", "unlikely friendship")),
    ("The House in the Cerulean Sea", "TJ Klune", "Contemporary Fiction", "Cozy", ("found family", "belonging")),
    ("Anxious People", "Fredrik Backman", "Contemporary Fiction", "Humorous", ("community", "compassion")),
    ("Britt-Marie Was Here", "Fredrik Backman", "Contemporary Fiction", "Uplifting", ("fresh start", "community")),
    ("The Storied Life of A. J. Fikry", "Gabrielle Zevin", "Contemporary Fiction", "Comforting", ("bookshop", "second chances")),
    ("Tomorrow, and Tomorrow, and Tomorrow", "Gabrielle Zevin", "Contemporary Fiction", "Bittersweet", ("friendship", "video games")),
    ("The Authenticity Project", "Clare Pooley", "Contemporary Fiction", "Optimistic", ("community", "honesty")),
    ("The Unlikely Pilgrimage of Harold Fry", "Rachel Joyce", "Contemporary Fiction", "Hopeful", ("journey", "redemption")),
    ("The Brilliant Life of Eudora Honeysett", "Annie Lyons", "Contemporary Fiction", "Tender", ("friendship", "aging")),
    ("The Reading List", "Sara Nisha Adams", "Contemporary Fiction", "Cozy", ("libraries", "community")),
    ("The Dictionary of Lost Words", "Pip Williams", "Contemporary Fiction", "Inspiring", ("language", "women's history")),
    ("The Measure", "Nikki Erlick", "Contemporary Fiction", "Thought-provoking", ("fate", "choices")),
    ("The Midnight Library", "Matt Haig", "Contemporary Fiction", "Hopeful", ("regret", "possibility")),
    ("The Humans", "Matt Haig", "Contemporary Fiction", "Humorous", ("humanity", "belonging")),
    ("Eleanor Oliphant Is Completely Fine", "Gail Honeyman", "Contemporary Fiction", "Tender", ("loneliness", "friendship")),
    ("The Rosie Result", "Graeme Simsion", "Contemporary Fiction", "Playful", ("neurodiversity", "family")),
    ("The Lido", "Libby Page", "Contemporary Fiction", "Uplifting", ("community", "local history")),
    ("The Switch", "Beth O'Leary", "Contemporary Fiction", "Charming", ("family", "second chances")),
    ("The Keeper of Stories", "Sally Page", "Contemporary Fiction", "Soulful", ("storytelling", "friendship")),
    ("The Authenticity Project", "Clare Pooley", "Contemporary Fiction", "Heartwarming", ("honesty", "neighbors")),
    ("The Unlikely Escape of Uriah Heep", "H. G. Parry", "Contemporary Fiction", "Whimsical", ("literature", "parallel worlds")),
    ("The Wishing Game", "Meg Shaffer", "Contemporary Fiction", "Magical", ("book lovers", "found family")),
    ("The Lost for Words Bookshop", "Stephanie Butland", "Contemporary Fiction", "Reflective", ("bookshop", "healing")),
    ("The Bookish Life of Nina Hill", "Abbi Waxman", "Contemporary Fiction", "Witty", ("book lovers", "family")),

    # Adventure and young adult
    ("The Hunger Games", "Suzanne Collins", "Young Adult", "Perilous", ("dystopia", "survival")),
    ("Catching Fire", "Suzanne Collins", "Young Adult", "Defiant", ("rebellion", "survival")),
    ("Mockingjay", "Suzanne Collins", "Young Adult", "Intense", ("revolution", "war")),
    ("The Maze Runner", "James Dashner", "Young Adult", "Suspenseful", ("dystopia", "puzzle")),
    ("The Scorch Trials", "James Dashner", "Young Adult", "Thrilling", ("survival", "dystopia")),
    ("The Book Thief", "Markus Zusak", "Young Adult", "Bittersweet", ("World War II", "books")),
    ("The Perks of Being a Wallflower", "Stephen Chbosky", "Young Adult", "Tender", ("coming of age", "friendship")),
    ("Looking for Alaska", "John Green", "Young Adult", "Wistful", ("coming of age", "grief")),
    ("An Abundance of Katherines", "John Green", "Young Adult", "Humorous", ("coming of age", "mathematics")),
    ("The Hate U Give", "Angie Thomas", "Young Adult", "Empowering", ("activism", "identity")),
    ("On the Come Up", "Angie Thomas", "Young Adult", "Inspiring", ("music", "self-expression")),
    ("Children of Blood and Bone", "Tomi Adeyemi", "Young Adult", "Epic", ("magic", "African mythology")),
    ("Children of Virtue and Vengeance", "Tomi Adeyemi", "Young Adult", "Courageous", ("magic", "resistance")),
    ("Six of Crows", "Leigh Bardugo", "Young Adult", "Adventurous", ("heist", "found family")),
    ("Crooked Kingdom", "Leigh Bardugo", "Young Adult", "Thrilling", ("heist", "loyalty")),
    ("The Raven Boys", "Maggie Stiefvater", "Young Adult", "Mysterious", ("psychic gifts", "friendship")),
    ("The Dream Thieves", "Maggie Stiefvater", "Young Adult", "Dreamlike", ("dreams", "friendship")),
    ("A Separate Peace", "John Knowles", "Young Adult", "Somber", ("friendship", "coming of age")),
    ("The Outsiders", "S. E. Hinton", "Young Adult", "Bittersweet", ("belonging", "class conflict")),
    ("The Golden Compass", "Philip Pullman", "Young Adult", "Wonder-filled", ("parallel worlds", "adventure")),
    ("The Book of Dust", "Philip Pullman", "Young Adult", "Mysterious", ("parallel worlds", "secrets")),
    ("The Inheritance Games", "Jennifer Lynn Barnes", "Young Adult", "Curious", ("puzzles", "inheritance")),
    ("A Good Girl's Guide to Murder", "Holly Jackson", "Young Adult", "Suspenseful", ("true crime", "school")),
    ("Truly Devious", "Maureen Johnson", "Young Adult", "Mysterious", ("boarding school", "cold case")),
    ("The Westing Game", "Ellen Raskin", "Young Adult", "Playful", ("puzzle", "inheritance")),
    ("The Cruel Prince", "Holly Black", "Young Adult", "Tense", ("fae", "political intrigue")),
    ("The Wicked King", "Holly Black", "Young Adult", "Suspenseful", ("fae", "court politics")),
    ("The Queen of Nothing", "Holly Black", "Young Adult", "Thrilling", ("fae", "betrayal")),
    ("The Invisible Life of Addie LaRue", "V. E. Schwab", "Fantasy", "Wistful", ("immortality", "identity")),
    ("Circe", "Madeline Miller", "Fantasy", "Empowering", ("Greek mythology", "witchcraft")),
    ("The Song of Achilles", "Madeline Miller", "Historical Fiction", "Bittersweet", ("Greek mythology", "love")),
    ("The Guest List", "Lucy Foley", "Mystery", "Suspenseful", ("isolated setting", "secrets")),
    ("The Paris Apartment", "Lucy Foley", "Mystery", "Mysterious", ("missing person", "Paris")),
    ("The Hunting Party", "Lucy Foley", "Mystery", "Tense", ("isolated setting", "friendship")),
    ("The Maid", "Nita Prose", "Mystery", "Curious", ("hotel", "amateur sleuth")),
    ("The Woman in Cabin 10", "Ruth Ware", "Mystery", "Thrilling", ("cruise ship", "witness")),
    ("In a Dark, Dark Wood", "Ruth Ware", "Mystery", "Unsettling", ("reunion", "secrets")),
    ("The Turn of the Key", "Ruth Ware", "Mystery", "Eerie", ("haunted house", "technology")),
    ("Fairy Tale", "Stephen King", "Fantasy", "Dark", ("parallel world", "quest")),
    ("The Institute", "Stephen King", "Horror", "Perilous", ("psychic abilities", "captivity")),
    ("La Belle Sauvage", "Philip Pullman", "Young Adult", "Adventurous", ("parallel worlds", "quest")),
    ("The House of Mirth", "Edith Wharton", "Literary Fiction", "Somber", ("social class", "ambition")),
    ("The Age of Innocence", "Edith Wharton", "Literary Fiction", "Wistful", ("social class", "forbidden love")),
    ("A Tree Grows in Brooklyn", "Betty Smith", "Literary Fiction", "Hopeful", ("coming of age", "family")),
    ("The Secret Garden", "Frances Hodgson Burnett", "Young Adult", "Uplifting", ("healing", "nature")),
    ("The Wind in the Willows", "Kenneth Grahame", "Fantasy", "Cozy", ("friendship", "river life")),
    ("The Call of the Wild", "Jack London", "Adventure", "Perilous", ("wilderness", "survival")),
    ("Treasure Island", "Robert Louis Stevenson", "Adventure", "Adventurous", ("pirates", "treasure hunt")),
    ("The Lost World", "Arthur Conan Doyle", "Adventure", "Wonder-filled", ("exploration", "prehistoric life")),
]


def main() -> None:
    if len(MOODS) != 50 or len(set(MOODS)) != 50:
        raise RuntimeError("Expected exactly 50 unique moods")
    if len({(title.casefold(), author.casefold()) for title, author, *_ in BOOKS}) < 200:
        raise RuntimeError("At least 200 unique book and author pairs are required")

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})
    added = 0
    try:
        initialize_search_schema(engine)
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": 741_051_905})
            existing_moods = set(connection.execute(text("SELECT name FROM moods")).scalars().all())
            missing_moods = [name for name in MOODS if name not in existing_moods]
            added_moods = 0
            for mood_name in missing_moods:
                result = connection.execute(
                    text("INSERT INTO moods (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                    {"name": mood_name},
                )
                added_moods += result.rowcount or 0
            if missing_moods and added_moods < 50:
                for mood_name in MOOD_BACKUPS:
                    result = connection.execute(
                        text("INSERT INTO moods (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                        {"name": mood_name},
                    )
                    added_moods += result.rowcount or 0
                    if added_moods == 50:
                        break

            seen_books: set[tuple[str, str]] = set()
            for title, author, genre_name, mood_name, keyword_names in BOOKS:
                book_key = (title.casefold(), author.casefold())
                if book_key in seen_books:
                    continue
                seen_books.add(book_key)
                book_id = connection.execute(
                    text("""
                        SELECT id FROM books
                        WHERE lower(trim(title)) = lower(trim(:title))
                          AND lower(trim(COALESCE(author, ''))) = lower(trim(:author))
                        LIMIT 1
                    """),
                    {"title": title, "author": author},
                ).scalar_one_or_none()
                if book_id is None:
                    book_id = connection.execute(
                        text("INSERT INTO books (title, author) VALUES (:title, :author) RETURNING id"),
                        {"title": title, "author": author},
                    ).scalar_one()
                    added += 1
                else:
                    continue

                genre_id = connection.execute(
                    text("INSERT INTO genres (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                    {"name": genre_name},
                ).scalar_one()
                mood_name = MOOD_ALIASES.get(mood_name, mood_name)
                mood_id = connection.execute(
                    text("INSERT INTO moods (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                    {"name": mood_name},
                ).scalar_one()
                connection.execute(
                    text("INSERT INTO book_genres (book_id, genre_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"),
                    {"book_id": book_id, "facet_id": genre_id},
                )
                connection.execute(
                    text("INSERT INTO book_moods (book_id, mood_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"),
                    {"book_id": book_id, "facet_id": mood_id},
                )
                for keyword_name in keyword_names:
                    keyword_id = connection.execute(
                        text("INSERT INTO keywords (name) VALUES (:name) ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING id"),
                        {"name": keyword_name},
                    ).scalar_one()
                    connection.execute(
                        text("INSERT INTO book_keywords (book_id, keyword_id) VALUES (:book_id, :facet_id) ON CONFLICT DO NOTHING"),
                        {"book_id": book_id, "facet_id": keyword_id},
                    )
                if added == 200:
                    break

            if added not in {0, 200}:
                raise RuntimeError(f"Expected to add 200 new books, added {added}; transaction rolled back")

        print(f"Added {added} new books and {added_moods} new moods with genre, mood and keyword tags. Existing books were preserved.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
