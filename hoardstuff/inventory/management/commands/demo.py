"""Fills an empty server with two sample people and their collections, to look around in."""

import io
import os
import sys
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from hoardstuff import card_games, extras, packages
from hoardstuff.accounts.models import User
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import named
from hoardstuff.files import keeping
from hoardstuff.groups import looking_after
from hoardstuff.groups.models import Group
from hoardstuff.inventory import additions, boxes, copies, covers, details, places, removing, spines
from hoardstuff.inventory.models import AdditionList, Collection, CollectionType, Item
from hoardstuff.inventory.series import maker_key
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.lists.keeping import Lists, put
from hoardstuff.packages import installed
from hoardstuff.plugins import Status, comic_title, series_name
from hoardstuff.tracking.models import Personal
from hoardstuff.wishes.models import Gift, Wish, WishLink, WishList

PASSWORD = "look-around"

# how far, and the rating | titles
SAID = """
read, 5|Dune, Kindred, Piranesi, Small Gods, The Princess Bride, Spirited Away, Alien, Wingspan
read, 4|Neuromancer, Hyperion, The Fifth Season, Guards! Guards!, Jaws, Heat, Azul, Codenames, Arrival
read, 3|Snow Crash, Ghostbusters II, Carcassonne, Catan
read, 2|Moonrise Kingdom
read, |The Martian, Jurassic Park, Ticket to Ride, Fargo
reading, |The Dispossessed
wanted, |Solaris, House of Leaves, Seven Samurai, Spirit Island, Station Eleven
stopped, |Leviathan Wakes
"""
# title | author | year | pages | format | series
BOOKS = """
Dune|Frank Herbert|1965|412|Paperback|Dune
The Left Hand of Darkness|Ursula K. Le Guin|1969|286|Paperback|Hainish Cycle
The Dispossessed|Ursula K. Le Guin|1974|341|Hardcover|Hainish Cycle
A Wizard of Earthsea|Ursula K. Le Guin|1968|205|Hardcover|Earthsea
Neuromancer|William Gibson|1984|271|Paperback|Sprawl
Snow Crash|Neal Stephenson|1992|480|Paperback|
Cryptonomicon|Neal Stephenson|1999|918|Hardcover|
Kindred|Octavia E. Butler|1979|264|Paperback|
Parable of the Sower|Octavia E. Butler|1993|299|Paperback|Earthseed
The Fifth Season|N. K. Jemisin|2015|468|Paperback|The Broken Earth
The Obelisk Gate|N. K. Jemisin|2016|433|Paperback|The Broken Earth
The Stone Sky|N. K. Jemisin|2017|416|Paperback|The Broken Earth
Guards! Guards!|Terry Pratchett|1989|355|Paperback|Discworld
Small Gods|Terry Pratchett|1992|381|Hardcover|Discworld
Night Watch|Terry Pratchett|2002|364|Hardcover|Discworld
Going Postal|Terry Pratchett|2004|394|Hardcover|Discworld
Hyperion|Dan Simmons|1989|482|Paperback|Hyperion Cantos
Station Eleven|Emily St. John Mandel|2014|333|Hardcover|
Piranesi|Susanna Clarke|2020|272|Hardcover|
Jonathan Strange & Mr Norrell|Susanna Clarke|2004|782|Hardcover|
Project Hail Mary|Andy Weir|2021|476|Audiobook|
The Martian|Andy Weir|2011|369|Ebook|
Ancillary Justice|Ann Leckie|2013|409|Paperback|Imperial Radch
All Systems Red|Martha Wells|2017|149|Hardcover|The Murderbot Diaries
Leviathan Wakes|James S. A. Corey|2011|582|Paperback|The Expanse
Children of Time|Adrian Tchaikovsky|2015|600|Paperback|Children of Time
Roadside Picnic|Arkady and Boris Strugatsky|1972|209|Paperback|
Solaris|Stanisław Lem|1961|204|Paperback|
The Name of the Rose|Umberto Eco|1980|512|Hardcover|
House of Leaves|Mark Z. Danielewski|2000|709|Paperback|
Watership Down|Richard Adams|1972|413|Hardcover|
The Hobbit|J. R. R. Tolkien|1937|310|Hardcover|
The Hobbit|J. R. R. Tolkien|2012|300|Ebook|
The Hobbit|J.R.R. Tolkien|2020||Audiobook|
"""
# What some of those are about: subject | titles
SUBJECTS = """
Science fiction|Dune, The Left Hand of Darkness, The Dispossessed, Neuromancer, Snow Crash, Hyperion, The Martian
Fantasy|A Wizard of Earthsea, The Fifth Season, Guards! Guards!, Small Gods, Piranesi, The Hobbit
Dragons|The Hobbit, Guards! Guards!, A Wizard of Earthsea
Artificial intelligence|Neuromancer, Hyperion
"""
# What sources list in some of those series: name | things, each with its year
WHOLE_SERIES = """
Dune|Dune, 1965; Dune Messiah, 1969; Children of Dune, 1976; God Emperor of Dune, 1981; Heretics of Dune, 1984; Chapterhouse: Dune, 1985
Earthsea|A Wizard of Earthsea, 1968; The Tombs of Atuan, 1971; The Farthest Shore, 1972; Tehanu, 1990; Tales from Earthsea, 2001; The Other Wind, 2001
Sprawl|Neuromancer, 1984; Count Zero, 1986; Mona Lisa Overdrive, 1988
The Broken Earth|The Fifth Season, 2015; The Obelisk Gate, 2016; The Stone Sky, 2017
Hyperion Cantos|Hyperion, 1989; The Fall of Hyperion, 1990; Endymion, 1996; The Rise of Endymion, 1997
Ghostbusters|Ghostbusters, 1984; Ghostbusters II, 1989; Ghostbusters: Afterlife, 2021; Ghostbusters: Frozen Empire, 2024
"""  # noqa: E501
# And what one maker made: type | maker | source | things, each with its year, and a number if it has one
WHOLE_MAKERS = """
music|Radiohead|musicbrainz|Pablo Honey, 1993; The Bends, 1995; OK Computer, 1997; Kid A, 2000; Amnesiac, 2001; Hail to the Thief, 2003; In Rainbows, 2007; The King of Limbs, 2011; A Moon Shaped Pool, 2016
lego|Icons|rebrickable|Titanic, 2021, 10294; Orchid, 2022, 10311; Lion Knights' Castle, 2022, 10305; Eiffel Tower, 2022, 10307; Rivendell, 2023, 10316; Tranquil Garden, 2023, 10315; Jazz Club, 2023, 10312
"""  # noqa: E501
# series | first number | how many | writer | year it started | year of the first | publisher | format
COMICS = """
Saga|1|9|Brian K. Vaughan|2012|2012|Image|Single issue
Ms. Marvel|1|6|G. Willow Wilson|2014|2014|Marvel|Digital
The Sandman|1|5|Neil Gaiman|1989|1989|DC Comics|Single issue
Hawkeye|1|7|Matt Fraction|2012|2012|Marvel|Single issue
Paper Girls|1|4|Brian K. Vaughan|2015|2016|Image|Paperback
Bone|1|3|Jeff Smith|1991|1991|Cartoon Books|Single issue
"""
COOKBOOKS = """
Salt Fat Acid Heat|Samin Nosrat|2017|462|Hardcover|
The Food Lab|J. Kenji López-Alt|2015|958|Hardcover|
Plenty|Yotam Ottolenghi|2010|288|Hardcover|
Jerusalem|Yotam Ottolenghi and Sami Tamimi|2012|319|Hardcover|
Mastering the Art of French Cooking|Julia Child, Louisette Bertholle and Simone Beck|1961|726|Hardcover|
Essentials of Classic Italian Cooking|Marcella Hazan|1992|688|Hardcover|
Small Fry|Lisa Brennan-Jobs|2018|381|Paperback|
Educated|Tara Westover|2018|334|Hardcover|
Braiding Sweetgrass|Robin Wall Kimmerer|2013|390|Paperback|
The Secret History|Donna Tartt|1992|524|Paperback|
Circe|Madeline Miller|2018|393|Hardcover|
Pachinko|Min Jin Lee|2017|490|Paperback|
Rebecca|Daphne du Maurier|1938|449|Paperback|
Middlemarch|George Eliot|1871|880|Paperback|
Dune|Frank Herbert|1965|412|Paperback|Dune
"""
# title | director | year | minutes | format | genre
FILMS = """
Alien|Ridley Scott|1979|117|4K Ultra HD|Science fiction
Blade Runner|Ridley Scott|1982|117|Blu-ray|Science fiction
Ghostbusters|Ivan Reitman|1984|105|4K Ultra HD|Comedy, Fantasy
Ghostbusters II|Ivan Reitman|1989|108|Blu-ray|Comedy, Fantasy
Ghostbusters: Afterlife|Jason Reitman|2021|124|Blu-ray|Comedy, Fantasy
The Thing|John Carpenter|1982|109|Blu-ray|Horror
Spirited Away|Hayao Miyazaki|2001|125|Blu-ray|Animation
My Neighbor Totoro|Hayao Miyazaki|1988|86|DVD|Animation
Princess Mononoke|Hayao Miyazaki|1997|134|Blu-ray|Animation
Heat|Michael Mann|1995|170|Blu-ray|Crime
Fargo|Joel Coen|1996|98|DVD|Crime
The Princess Bride|Rob Reiner|1987|98|DVD|Adventure
Jurassic Park|Steven Spielberg|1993|127|4K Ultra HD|Adventure
Jaws|Steven Spielberg|1975|124|4K Ultra HD|Thriller
Seven Samurai|Akira Kurosawa|1954|207|DVD|Drama
Arrival|Denis Villeneuve|2016|116|Blu-ray|Science fiction
Mad Max: Fury Road|George Miller|2015|120|Blu-ray|Action
The Grand Budapest Hotel|Wes Anderson|2014|99|Blu-ray|Comedy
Moonrise Kingdom|Wes Anderson|2012|94|DVD|Comedy
Parasite|Bong Joon Ho|2019|132|Blu-ray|Thriller
Galaxy Quest|Dean Parisot|1999|102|DVD|Comedy
Hot Fuzz|Edgar Wright|2007|121|DVD|Comedy
Shaun of the Dead|Edgar Wright|2004|99|DVD|Comedy
Paddington 2|Paul King|2017|103|Blu-ray|Family
The Iron Giant|Brad Bird|1999|87|DVD|Animation
Clue|Jonathan Lynn|1985|94|DVD|Comedy
Everything Everywhere All at Once|Daniel Kwan and Daniel Scheinert|2022|139|4K Ultra HD|Science fiction
"""
# title | director | year | minutes, in one box
IN_A_BOX = """
The Fellowship of the Ring|Peter Jackson|2001|228
The Two Towers|Peter Jackson|2002|235
The Return of the King|Peter Jackson|2003|263
"""
# title | creator | year | season | how many there are
SERIES = """
The Wire|David Simon|2002|1|5
The Wire|David Simon|2003|2|5
The Wire|David Simon|2006|4|5
Twin Peaks|David Lynch and Mark Frost|1990|1|3
"""
# title | artist | year | label | format | genre
ALBUMS = """
Kind of Blue|Miles Davis|1959|Columbia|LP|Jazz
A Love Supreme|John Coltrane|1965|Impulse!|LP|Jazz
Rumours|Fleetwood Mac|1977|Warner Bros.|LP|Rock
The Dark Side of the Moon|Pink Floyd|1973|Harvest|LP|Rock
Blue|Joni Mitchell|1971|Reprise|LP|Folk
Hounds of Love|Kate Bush|1985|EMI|LP|Pop
Remain in Light|Talking Heads|1980|Sire|LP|Rock
Purple Rain|Prince and the Revolution|1984|Warner Bros.|LP|Pop
Songs in the Key of Life|Stevie Wonder|1976|Tamla|LP|Soul
Graceland|Paul Simon|1986|Warner Bros.|CD|Pop
Dummy|Portishead|1994|Go! Beat|CD|Trip hop
Mezzanine|Massive Attack|1998|Virgin|CD|Trip hop
OK Computer|Radiohead|1997|Parlophone|CD|Rock
In Rainbows|Radiohead|2007|Self-released|Digital|Rock
Homogenic|Björk|1997|One Little Indian|CD|Electronic
Discovery|Daft Punk|2001|Virgin|CD|Electronic
The Miseducation of Lauryn Hill|Lauryn Hill|1998|Ruffhouse|CD|Hip hop
Illmatic|Nas|1994|Columbia|CD|Hip hop
Nevermind|Nirvana|1991|DGC|Cassette|Rock
Automatic for the People|R.E.M.|1992|Warner Bros.|Cassette|Rock
Carrie & Lowell|Sufjan Stevens|2015|Asthmatic Kitty|Digital|Folk
Lemonade|Beyoncé|2016|Parkwood|Digital|R&B
"""
# title | designer | year | fewest | most | minutes | age | kind
GAMES = """
Catan|Klaus Teuber|1995|3|4|75|10|Base game
Ticket to Ride|Alan R. Moon|2004|2|5|60|8|Base game
Carcassonne|Klaus-Jürgen Wrede|2000|2|5|45|7|Base game
Pandemic|Matt Leacock|2008|2|4|45|8|Base game
Wingspan|Elizabeth Hargrave|2019|1|5|70|10|Base game
Wingspan: European Expansion|Elizabeth Hargrave|2019|1|5|70|10|Expansion
Catan: Seafarers|Klaus Teuber|1997|3|4|90|10|Expansion
Azul|Michael Kiesling|2017|2|4|45|8|Base game
Root|Cole Wehrle|2018|2|4|90|10|Base game
Spirit Island|R. Eric Reuss|2017|1|4|120|13|Base game
Terraforming Mars|Jacob Fryxelius|2016|1|5|120|12|Base game
Gloomhaven|Isaac Childres|2017|1|4|120|14|Base game
Codenames|Vlaada Chvátil|2015|2|8|15|14|Base game
Splendor|Marc André|2014|2|4|30|10|Base game
Cascadia|Randy Flynn|2021|1|4|45|10|Base game
Everdell|James A. Wilson|2018|1|4|80|13|Base game
Dominion|Donald X. Vaccarino|2008|2|4|30|13|Base game
Hive|John Yianni|2001|2|2|20|9|Base game
"""
# game | what was made for it, with its year
EXPANSIONS = """
Wingspan|European Expansion, 2019; Oceania Expansion, 2020; Asia, 2023
Catan|Seafarers, 1997; Cities & Knights, 1998; Traders & Barbarians, 2007; Explorers & Pirates, 2013
Root|The Riverfolk Expansion, 2018; The Underworld Expansion, 2020; The Marauder Expansion, 2022
"""
# title | developer | year | publisher | platform | format | what there is | genre | series
VIDEO_GAMES = """
The Legend of Zelda: Breath of the Wild|Nintendo|2017|Nintendo|Nintendo Switch|Cartridge|Complete|Adventure|Zelda
The Legend of Zelda: Ocarina of Time|Nintendo|1998|Nintendo|Nintendo 64|Cartridge|Game only|Adventure|Zelda
Super Mario Odyssey|Nintendo|2017|Nintendo|Nintendo Switch|Cartridge|Complete|Platformer|Super Mario
Super Mario World|Nintendo|1990|Nintendo|Super Nintendo|Cartridge|Game only|Platformer|Super Mario
Metroid Prime|Retro Studios|2002|Nintendo|GameCube|Disc|Complete|Adventure|Metroid
Tetris|Nintendo|1989|Nintendo|Game Boy|Cartridge|Box, no manual|Puzzle|
Hades|Supergiant Games|2020|Supergiant Games|Nintendo Switch|Cartridge|Complete|Role-playing|Hades
Hades|Supergiant Games|2020|Supergiant Games|Windows|Digital||Role-playing|Hades
Bloodborne|FromSoftware|2015|Sony|PlayStation 4|Disc|Complete|Role-playing|
Shadow of the Colossus|Team Ico|2005|Sony|PlayStation 2|Disc|Complete|Adventure|
Final Fantasy VII|Square|1997|Square|PlayStation|Disc|Complete|Role-playing|Final Fantasy
Journey|Thatgamecompany|2012|Sony|PlayStation 3|Digital||Adventure|
Halo: Combat Evolved|Bungie|2001|Microsoft|Xbox|Disc|Box, no manual|Shooter|Halo
Portal 2|Valve|2011|Valve|Xbox 360|Disc|Complete|Puzzle|Portal
Disco Elysium|ZA/UM|2019|ZA/UM|Windows|Digital||Role-playing|
Myst|Cyan|1993|Broderbund|Mac|Disc|Complete|Puzzle|Myst
Sonic the Hedgehog|Sonic Team|1991|Sega|Sega Genesis / Mega Drive|Cartridge|Complete|Platformer|Sonic the Hedgehog
"""
# Where things were bought, and roughly what they cost there.
STORES = [("Corner Books", 9), ("The Record Exchange", 14), ("Online", 17), ("Flea market", 3), ("Game Haven", 32)]
# name | set number | year | theme | pieces | what there is | whether it is built
SETS = """
NASA Apollo Saturn V|21309-1|2017|LEGO Ideas and CUUSOO|1969|Complete|Built
Typewriter|21327-1|2021|LEGO Ideas and CUUSOO|2079|No box|Built
Orchid|10311-1|2022|Icons|608|Complete|Built
Lion Knights' Castle|10305-1|2022|Icons|4514|Complete|In pieces
Tree House|21318-1|2019|LEGO Ideas and CUUSOO|3036|Sealed|
Medieval Blacksmith|21325-1|2021|LEGO Ideas and CUUSOO|2164|Complete|Built
Titanic|10294-1|2021|Icons|9092|Complete|Built
Galaxy Explorer|10497-1|2022|Icons|1254|Complete|Built
AT-AT|75313-1|2021|Star Wars|6785|Complete|Built
Millennium Falcon|75257-1|2019|Star Wars|1353|No box|In pieces
Medieval Castle|31120-1|2021|Creator|1426|Complete|Built
Ferrari Daytona SP3|42143-1|2022|Technic|3778|Sealed|
"""
# name | game | year | set | number in it | rarity | finish | grade
CARDS = """
Lightning Bolt|Magic: The Gathering|1994|Revised Edition|162|Common|Regular|
Lightning Bolt|Magic: The Gathering|2009|Magic 2010|146|Common|Foil|
Counterspell|Magic: The Gathering|1997|Tempest|57|Common|Regular|
Serra Angel|Magic: The Gathering|1994|Revised Edition|39|Uncommon|Regular|
Llanowar Elves|Magic: The Gathering|1999|Urza's Legacy||Common|Regular|
Pikachu|Pokémon|1999|Base Set|58|Common|Regular|
Charizard|Pokémon|1999|Base Set|4|Rare|Foil|PSA 6
Sol Ring|Magic: The Gathering|1994|Revised Edition||Uncommon|Regular|
Breya, Etherium Shaper|Magic: The Gathering|2016|Commander 2016||Mythic|Foil|
Etherium Sculptor|Magic: The Gathering|2016|Commander 2016||Common|Regular|
Master of Etherium|Magic: The Gathering|2016|Commander 2016||Rare|Regular|
Thopter Foundry|Magic: The Gathering|2016|Commander 2016||Uncommon|Regular|
Island|Magic: The Gathering|2016|Commander 2016||Common|Regular|
Snorlax|Pokémon|1999|Jungle|11|Rare|Foil|
Dark Magician|Yu-Gi-Oh!|2002|Legend of Blue Eyes White Dragon|LOB-005|Ultra Rare||
"""
# card | what kind it is | its colors | how many there are | the deck it is in | how many of them
PLAYED = """
Breya, Etherium Shaper|Legendary Artifact Creature — Human|White, Blue, Black, Red|1|Artifact Deck|1
Sol Ring|Artifact|Colorless|2|Artifact Deck|1
Etherium Sculptor|Artifact Creature — Vedalken Artificer|Blue|1|Artifact Deck|1
Master of Etherium|Artifact Creature — Vedalken Wizard|Blue|1|Artifact Deck|1
Thopter Foundry|Artifact|White, Blue, Black|1|Artifact Deck|1
Island|Basic Land — Island|Blue|12|Artifact Deck|8
Llanowar Elves|Creature — Elf Druid|Green|4|Old friends|4
Counterspell|Instant|Blue|1||
Serra Angel|Creature — Angel|White|1|Old friends|1
"""
# Lincoln cents, for a coin book that is well under way: a year and mint, and what is special about it
CENTS = """
1909 VDB, 1910, 1911, 1912, 1913, 1914, 1915, 1916, 1917, 1917-D, 1918, 1918-S, 1919, 1919-D, 1919-S, 1920, 1920-D,
1923, 1924, 1925, 1926, 1927, 1927-D, 1928, 1929, 1929-D, 1929-S, 1930, 1930-D, 1930-S, 1934, 1934-D, 1935, 1935-D,
1935-S, 1936, 1936-D, 1936-S, 1937, 1937-D, 1937-S, 1938, 1939, 1940, 1940-D, 1940-S, 1941, 1941-D, 1941-S, 1942,
1942-D, 1942-S, 1943, 1943-D, 1943-S, 1944, 1944-D, 1944-S, 1945, 1945-D, 1945-S, 1946, 1946-D, 1947, 1948, 1949-D,
1950, 1950-D, 1951, 1951-D, 1952, 1952-D, 1953-D, 1954, 1955, 1955 doubled die, 1956-D, 1957, 1957-D, 1958, 1958-D
"""
# name | country | year | kind | face value | catalogue number | grade
COINS = """
Morgan dollar|United States|1881|Coin|1 dollar|KM# 110|Extremely fine
Walking Liberty half dollar|United States|1942|Coin|50 cents|KM# 142|Very fine
Buffalo nickel|United States|1936|Coin|5 cents|KM# 134|Fine
Mercury dime|United States|1944|Coin|10 cents|KM# 140|Very fine
Wheat cent|United States|1909|Coin|1 cent|KM# 132|Fine
Sower|France|1960|Coin|1 franc|KM# 925.1|Uncirculated
Sower|France|1916|Coin|50 centimes|KM# 854|Very fine
Antoine de Saint-Exupéry|France|1994|Banknote|50 francs|Pick 157|About uncirculated
Penny|United Kingdom|1967|Coin|1 penny|KM# 897|Extremely fine
Sixpence|United Kingdom|1953|Coin|6 pence|KM# 889|Very fine
Crown|United Kingdom|1965|Coin|5 shillings|KM# 910|Uncirculated
Loon dollar|Canada|1987|Coin|1 dollar|KM# 157|Uncirculated
Maple leaf cent|Canada|1967|Coin|1 cent|KM# 65|Very fine
Kangaroo penny|Australia|1951|Coin|1 penny|KM# 43|Fine
"""
# name | country | year | face value | catalogue number | state
STAMPS = """
Penny Red|United Kingdom|1864|1 penny|SG 43|Used
Machin definitive|United Kingdom|1967|4 pence|SG 731|Used
Inland mail|United Kingdom|1953|2½ pence|SG 519|Mint, hinged
Marianne|France|1945|2 francs|Yvert 713|Used
Sower|France|1907|10 centimes|Yvert 138|Used
Sweden, three crowns|Sweden|1951|5 öre|Michel 355|Mint, never hinged
Moon landing|United States|1969|10 cents|Scott C76|Mint, never hinged
Liberty Bell|United States|1926|2 cents|Scott 627|Used
Overland Express|Canada|1951|15 cents|Scott 314|Mint, hinged
"""
# title | artist | year | kind | made with | what it shows | size | the picture that stands in for it
ART = """
Harbour before the rain|Ines Moreau|2016|Painting|Oil on canvas|sea, boats|50 × 70 cm|140x100 #8fb3c4 #2c5a73 #f1e2c0
Untitled|Ines Moreau|2018|Painting|Acrylic on board|flowers|40 × 30 cm|90x120 #f3d9d0 #55692c #d9412b
Our street in winter|Tomasz Lind|2021|Painting|Watercolour|houses, snow|24 × 32 cm|128x96 #dfe6ee #7a8798 #f4b81f
Fox at the bins|Tomasz Lind|2020|Print|Linocut|animals, fox|30 × 30 cm|110x110 #f2ede4 #1f2a35 #e9793a
Long dune|Adaeze Bello|2012|Photograph|Silver print|desert|30 × 90 cm|210x70 #e9e4da #8d8172 #cfc6b8
Sleeping heron|Adaeze Bello|2019|Sculpture|Bronze|animals, birds|38 × 14 × 12 cm|70x130 #d8d2c6 #4b4238 #a8793a
"""
# title | maker | year | kind | metal | stones | size
JEWELRY = """
Grandma's engagement ring||1948|Ring|18k gold|Diamond, sapphire|Size 6½
Pearl drop earrings|Lumen & Daughter|2015|Earrings|14k gold|Pearl|
Moon pendant|Lumen & Daughter|2019|Pendant|Sterling silver|Moonstone|45 cm chain
Leaf brooch||1925|Brooch or pin|Sterling silver|Marcasite|
Charm bracelet||1972|Bracelet|Sterling silver||18 cm
Everyday studs||2022|Earrings|Platinum|Diamond|
"""
# name | brand | nib | ink
PENS = """
Safari|Lamy|Medium|Blue
Metropolitan|Pilot|Fine|Black
2000|Lamy|Extra fine|Green
Kaweco Sport|Kaweco|Broad|Violet
"""


# what | file name | whether the others see it | text
PAPERS = [
    ("rules", "House rules.pdf", True, "HOUSE RULES\n\nThe youngest starts.\nWhoever wins puts it away."),
    ("receipt", "Game Haven.pdf", False, "GAME HAVEN\n\nTicket to Ride   38.50\nCard sleeves   4.00\n\nTotal   42.50"),
]
# type, or nothing | title | maker | year | how many | note | one of the most wanted | shop and price
CHRISTMAS = """
|Wool socks|||3|Size 42, any colour but grey||Corner Knits, 12.50
books|A Memory Called Empire|Arkady Martine|2019|1|||
video-games|Metroid Prime Remastered|Retro Studios|2023|1|For the Switch||
lego|Rivendell|Icons|2023|1|||
board-games|Wingspan: Oceania Expansion|Elizabeth Hargrave|2020|1||yes|Game Haven, 34.95
dvds|Perfect Days|Wim Wenders|2023|1|Blu-ray if they have it||
"""
BIRTHDAY = """
music|Ágætis byrjun|Sigur Rós|1999|1|On LP, please|yes|
|Cast iron pan|||1|26 cm||Kitchen Corner, 45
books|Vegetable Kingdom|Bryant Terry|2020|1|||
"""
# title | colour of its box or cover | of the words | of a band | how long and how wide its side is, in millimetres
SPINES = """
Catan|#b3261e|#ffd34d|#7c1712|295|75
Wingspan|#dfe9ec|#1d4b5a|#7fb2bd|296|74
Dune|#e08a2b|#2b1405|#c25a12|178|27
Piranesi|#1f2a44|#e8c37a|#b5482f|222|28
The Hobbit|#24513a|#f3e3b0|#c9a13d|198|26
Homogenic|#c7ccd1|#7a1320|#a4adb5|118|6.5
"""
# What some of them are worth now, by someone's own estimate.
WORTH = {
    "NASA Apollo Saturn V": 210, "Typewriter": 260, "Lion Knights' Castle": 380, "Tree House": 290, "Gloomhaven": 95,
    "Super Mario World": 28, "Metroid Prime": 24, "Final Fantasy VII": 45, "The Legend of Zelda: Ocarina of Time": 40,
}  # fmt: skip


def rows(block: str) -> list[list[str]]:
    return [line.split("|") for line in block.strip().splitlines()]


def _side(title, color, ink, band, long, wide):
    """Stands in for a photo of a spine, lying on its side."""
    size = round(5 * long), round(5 * wide)
    side = Image.new("RGB", size, color)
    pen = ImageDraw.Draw(side)
    for x in (0.04, 0.9):
        pen.rectangle((size[0] * x, 0, size[0] * (x + 0.06), size[1]), band)
    font = ImageFont.load_default(min(size[1] * 0.62, 1.2 * size[0] / len(title)))
    pen.text((size[0] * 0.47, size[1] / 2), title, ink, font, anchor="mm")
    return spines.cut(side)


def _artwork(look: str) -> Image.Image:
    """Stands in for a photo of a picture on the wall: some land, something in it, and a frame of its own shape."""
    size, sky, land, thing = look.split()
    wide, high = (6 * int(side) for side in size.split("x"))
    made = Image.new("RGB", (wide, high), sky)
    pen = ImageDraw.Draw(made)
    pen.ellipse((-wide * 0.3, high * 0.62, wide * 0.9, high * 1.6), land)
    pen.ellipse((wide * 0.4, high * 0.72, wide * 1.4, high * 1.7), land)
    middle, across = (wide * 0.64, high * 0.4), min(wide, high) * 0.19
    pen.ellipse((middle[0] - across, middle[1] - across, middle[0] + across, middle[1] + across), thing)
    return made


class Command(BaseCommand):
    help = "Fill an empty server with sample people and collections."

    def _turn_everything_on(self) -> None:
        """A new server has nothing on, and there is something of everything here."""
        if packages.lacks(usual := packages.usual()):
            installed.choose(on=usual)
            sys.stdout.flush()
            os.execv(sys.executable, [sys.executable, *sys.argv])  # packages are only read when Python starts
        CollectionType.objects.filter(builtin=True).update(offered=True)
        for key in extras.APPS:
            extras.turn(key, True)

    @transaction.atomic
    def handle(self, **options):
        if User.objects.exists():
            raise CommandError("This server already has accounts. The demo is only for an empty one.")
        self._turn_everything_on()
        alex = User(username="alex", name="Alex", email="alex@example.org", is_staff=True)
        robin = User(username="robin", name="Robin", email="robin@example.org")
        for person in (alex, robin):
            person.set_password(PASSWORD)
            person.save()

        family = Group.objects.create(name="The household")
        family.people.create(user=alex, manager=True)
        family.people.create(user=robin)
        kim = looking_after.add(family, "Kim")  # four years old
        self.family = family

        def shelf(owner, name, slug, wall):
            return Collection.objects.create(
                owner=owner, name=name, type=CollectionType.objects.get(slug=slug), wall=wall
            )

        books = shelf(alex, "Alex's books", "books", "petrol")
        about = {subject: titles.split(", ") for subject, titles in rows(SUBJECTS)}
        for i, (title, maker, year, pages, fmt, series) in enumerate(rows(BOOKS)):
            subjects = ", ".join(subject for subject, titles in about.items() if title in titles)
            where = "Bedroom > Tall bookcase" if i % 3 else "Hallway > Bookcase"
            self._add(
                books,
                alex,
                title,
                maker,
                year,
                where,
                format=fmt,
                pages=int(pages) if pages else "",
                series=series,
                subjects=subjects,
            )
        hers = shelf(robin, "Robin's books", "books", "rose")
        for title, maker, year, pages, fmt, series in rows(COOKBOOKS):
            where = "Study > Shelf over the desk"
            self._add(hers, robin, title, maker, year, where, format=fmt, pages=int(pages), series=series)
        hers.memberships.create(user=alex, role="viewer")

        films = shelf(alex, "Film night", "dvds", "brick")
        for title, maker, year, minutes, fmt, genre in rows(FILMS):
            self._add(
                films,
                alex,
                title,
                maker,
                year,
                "Living room > TV cabinet",
                format=fmt,
                runtime=int(minutes),
                genre=genre,
            )
        cabinet = "Living room > TV cabinet"
        box = self._add(films, alex, "The Lord of the Rings: The Trilogy", "Peter Jackson", 2003, cabinet, format="DVD")
        for number, (title, maker, year, minutes) in enumerate(rows(IN_A_BOX), 1):
            film = boxes.start(box, by=alex)
            film.title, film.maker, film.year = title, maker, int(year)
            film.series, film.series_number = "The Lord of the Rings", str(number)
            film.data |= {"runtime": int(minutes), "genre": ["Fantasy", "Adventure"]}
            film.save()
        for title, maker, year, season, count in rows(SERIES):
            self._add(films, alex, title, maker, year, cabinet, format="DVD", seasons=[season], season_count=int(count))
        music = shelf(robin, "Our music", "music", "mustard")
        for title, maker, year, label, fmt, genre in rows(ALBUMS):
            self._add(
                music, robin, title, maker, year, "Living room > Record cabinet", format=fmt, label=label, genre=genre
            )
        games = shelf(alex, "Games cupboard", "board-games", "cobalt")
        for title, maker, year, low, high, minutes, age, kind in rows(GAMES):
            details = {"min_players": int(low), "max_players": int(high), "minutes": int(minutes), "min_age": int(age)}
            self._add(games, alex, title, maker, year, "Hallway > Cupboard", format=kind, **details)
        games.items.filter(maker__in=["Elizabeth Hargrave", "Cole Wehrle"]).update(owner=robin)
        games.items.filter(maker__in=["Klaus Teuber", "Isaac Childres"]).update(owner=alex)
        played = shelf(robin, "Video games", "video-games", "slate")
        for title, maker, year, publisher, platform, fmt, complete, genre, series in rows(VIDEO_GAMES):
            self._add(
                played, robin, title, maker, year, "Living room > TV cabinet", publisher=publisher, platform=platform,
                format=fmt, complete=complete, genre=genre, series=series,
                shop="Steam" if (platform, fmt) == ("Windows", "Digital") else "",
            )  # fmt: skip
        zelda = "The Legend of Zelda: Breath of the Wild"
        extra = self._add(
            played, robin, f"{zelda} Expansion Pass", "Nintendo", 2017, "",
            platform="Nintendo Switch", format="Digital",
        )  # fmt: skip
        additions.join(extra, played.items.get(title=zelda))
        for name, things in rows(EXPANSIONS):
            listed = [thing.strip().rsplit(", ", 1) for thing in things.split(";")]
            AdditionList.objects.create(
                item=games.items.get(title=name), source="wikidata", source_url="https://www.wikidata.org/",
                members=[{"title": f"{name}: {title}", "date": year} for title, year in listed],
                checked_at=timezone.now(),
            )  # fmt: skip
        self._know_series(books, films)
        comics = shelf(robin, "Comics", "comics", "rose")
        comics.memberships.create(user=alex, role="viewer")
        for name, first, many, maker, began, year, publisher, fmt in rows(COMICS):
            for number in range(int(first), int(first) + int(many)):
                self._add(
                    comics, robin, comic_title(name, str(number), fmt), maker, year, "Study > Long box",
                    series=series_name(name, int(began)), number=str(number), publisher=publisher, format=fmt,
                    file="Marvel Comics" if fmt == "Digital" else "",
                )  # fmt: skip
        for shared in (films, music, games, played):
            shared.memberships.create(group=family, role="member")
            shared.joint = True
            shared.save()
        films.items.filter(title__in=["My Neighbor Totoro", "Paddington 2"]).update(owner=kim)

        attic = shelf(alex, "Kits in the attic", "lego", "moss")
        for title, number, year, theme, pieces, state, built in rows(SETS):
            self._add(
                attic,
                alex,
                title,
                theme,
                year,
                "Attic",
                set_number=number,
                pieces=int(pieces),
                state=state,
                built=built,
            )
        self._know_makers(music=music, lego=attic)
        cards = shelf(robin, "Card binder", "card-games", "plum")
        for title, game, year, its_set, number, rarity, finish, grade in rows(CARDS):
            self._add(
                cards, robin, title, game, year, "Study > Shelf over the desk", series=its_set, number=number,
                rarity=rarity, finish=finish, grade=grade,
            )  # fmt: skip
        cards.memberships.create(user=alex, role="viewer")
        self._decks(cards)
        tray = shelf(alex, "Grandad's coins", "coins", "petrol")
        for title, country, year, kind, face_value, number, grade in rows(COINS):
            self._add(
                tray, alex, title, country, year, "Study > Drawer", kind=kind, face_value=face_value,
                catalogue_number=number, grade=grade,
            )  # fmt: skip
        for one in " ".join(CENTS.split()).split(", "):
            date_and_mint, _space, variety = one.partition(" ")
            year, _dash, mint = date_and_mint.partition("-")
            self._add(
                tray, alex, "Lincoln cent", "United States", year, "Study > Drawer", kind="Coin", face_value="1 cent",
                mint_mark=mint, variety=variety,
            )  # fmt: skip
        book = named("coin-books", "book")
        for key, name in (
            ("us-cent-wheat", "Lincoln wheat cents, 1909 to 1958"),
            ("us-dollar-morgan", "Morgan dollars, 1878 to 1921"),
        ):
            bundles.start(book, tray, name, {"printed": key})
        pennies = "1937-1940\n1944-1949\n? 1950\n? 1951\n1953\n1961-1967"
        said = {"maker": "United Kingdom", "face_value": "1 penny", "lines": pennies}
        bundles.start(book, tray, "British pennies, 1937 to 1967", said)
        stamps = shelf(alex, "Stamp album", "stamps", "brick")
        for title, country, year, face_value, number, state in rows(STAMPS):
            self._add(
                stamps, alex, title, country, year, "Study > Drawer", face_value=face_value,
                catalogue_number=number, state=state,
            )  # fmt: skip
        classics = "1840 Penny Black\n1840 Twopenny Blue\n1864 Penny Red\n1953 Inland mail\n1967 Machin definitive"
        said = {"maker": "United Kingdom", "lines": classics}
        bundles.start(named("stamp-books", "book"), stamps, "British classics", said)

        walls = shelf(alex, "On our walls", "art", "slate")
        for title, artist, year, kind, medium, shows, size, picture in rows(ART):
            made = self._add(
                walls, alex, title, artist, year, "Living room", format=kind, medium=medium,
                shows=shows.split(", "), size=size,
            )  # fmt: skip
            covers.choose(made, covers.add(made, _artwork(picture), by=alex))
            made.save()
        jewels = shelf(robin, "Jewelry box", "jewelry", "plum")
        for title, maker, year, kind, metals, stones, size in rows(JEWELRY):
            self._add(
                jewels, robin, title, maker, year, "Bedroom > Dresser", format=kind, metals=metals.split(", "),
                stones=stones.split(", ") if stones else "", size=size,
            )  # fmt: skip
        jewels.memberships.create(user=alex, role="viewer")

        pen = CollectionType.objects.create(
            slug="fountain-pens", name="Fountain pens", noun="pen", maker_label="Brand", shape="box",
            lookup="none", created_by=alex,
            fields=[
                {"key": "nib", "label": "Nib", "kind": "choice", "options": ["Extra fine", "Fine", "Medium", "Broad"],
                 "column": True},
                {"key": "ink", "label": "Ink in it", "kind": "text", "column": True},
            ],
        )  # fmt: skip
        pens = Collection.objects.create(owner=alex, name="Pens in the drawer", type=pen, wall="rose")
        for title, brand, nib, ink in rows(PENS):
            self._add(pens, alex, title, brand, "", "Study > Drawer", nib=nib, ink=ink)

        for title, color, ink, band, long, wide in rows(SPINES):
            for item in Item.objects.filter(title=title):
                if not item.look.digital:
                    spines.keep(item, _side(title, color, ink, band, float(long), float(wide)), own=True)

        for what, name, shared, text in PAPERS:
            self._paper(alex, "Ticket to Ride", what, name, text=text, shared=shared)
        for title, how, days, to, got in (
            ("Ticket to Ride", "sold", 40, "A neighbour", 15), ("The Hobbit", "given", 200, "Robin's sister", None),
        ):  # fmt: skip
            again = Item.objects.filter(title=title).order_by("pk").first()
            old = copies.set_apart(again, by=alex) if again.copies > 1 else None
            old = old or self._add(again.collection, alex, title, again.maker, again.year, "Attic")
            removing.let_go(old, how, on=date.today() - timedelta(days=days), to=to, got=got)
        removing.put_in_bin(self._add(films, alex, "Untitled disc", "", "", "Attic", format="DVD"), by=alex)

        for said, titles in rows(SAID):
            step, rating = said.split(", ")
            things = Item.objects.filter(title__in=titles.split(", ")).exclude(collection__owner=robin, title="Dune")
            for item in things:
                Personal.objects.create(user=alex, item=item, status=step, rating=int(rating) if rating else None)

        self._list(alex, "Favorites", ["Alien", "Dune", "Hades", "Kindred", "Piranesi", "Spirit Island", "Small Gods"])
        sunday = self._list(
            alex, "Rainy Sunday",
            ["Everdell", "Going Postal", "Journey", "My Neighbor Totoro", "Paddington 2", "The Hobbit",
             "Ticket to Ride", "Wingspan", "The Princess Bride"],
        )  # fmt: skip
        sunday.note, sunday.wall = "For when nobody wants to go out.", "petrol"
        sunday.save()
        sunday.memberships.create(user=robin)
        reading = self._list(robin, "Book club picks", ["Circe", "Pachinko", "Rebecca", "Braiding Sweetgrass"])
        reading.memberships.create(group=family, adds=True)
        put(
            reading,
            Item.objects.filter(title__in=["Piranesi", "Kindred"], collection=books).values_list("pk", flat=True),
            by=alex,
        )

        christmas = self._wishes(alex, "Christmas", CHRISTMAS)
        christmas.note, christmas.wall = "Second-hand is fine for everything but the socks.", "moss"
        christmas.save()
        christmas.memberships.create(group=family)
        birthday = self._wishes(robin, "Birthday in March", BIRTHDAY)
        birthday.memberships.create(user=alex)
        Gift.objects.create(wish=birthday.wishes.get(title="Cast iron pan"), person=alex)
        Gift.objects.create(wish=christmas.wishes.get(title="Wool socks"), name="Aunt Jo")
        self._going(alex, "Hades")
        self._going(alex, "Project Hail Mary", seconds_heard=5 * 3600 + 20 * 60)
        self._going(alex, "Cryptonomicon", pages_read=214)
        self._lend("Snow Crash", alex, "Jo from work", 41, due=-6, note="Said it was for the train.")
        self._lend("Neuromancer", alex, robin, 12)
        self._lend("Jaws", alex, "Jo from work", 9, due=12)
        self._lend("Everdell", alex, "Priya next door", 4, due=10)
        self._lend("Clue", alex, "Priya next door", 90, back=70)
        self._lend("Circe", robin, alex, 16, due=14)
        catan = Item.objects.get(title="Catan")
        for number, title in enumerate(("Catan", "Ticket to Ride", "Hades"), 1):
            Item.objects.filter(title=title).first().tags.create(code=f"{number:04}")
        BorrowRequest.objects.create(item=catan, user=robin, message="For game night at my sister's?")
        self.stdout.write(f"Ready. Sign in as alex or robin, password {PASSWORD}")
        if installed.choices()["decided"]:  # a server may run already, without what was turned on here
            self.stdout.write("If HoardStuff is running, restart it first: docker compose restart hoardstuff")

    def _know_series(self, *shelves):
        for name, things in rows(WHOLE_SERIES):
            members = [thing.strip().rsplit(", ", 1) for thing in things.split(";")]
            for shelf in shelves:
                if made := shelf.items.filter(series=name).first():
                    listed = [
                        {"title": title, "number": str(number), "date": year, "maker": made.maker}
                        for number, (title, year) in enumerate(members, 1)
                    ]
                    shelf.series.create(
                        series_key=made.series_key, name=name, source="wikidata", members=listed,
                        checked_at=timezone.now(),
                    )  # fmt: skip

    def _know_makers(self, **shelves):
        for kind, maker, source, things in rows(WHOLE_MAKERS):
            split = [thing.strip().split(", ") for thing in things.split(";")]
            listed = [
                {
                    "title": title,
                    "date": year,
                    **({"number": number[0], "source_id": f"{number[0]}-1"} if number else {}),
                }
                for title, year, *number in split
            ]
            shelves[kind].series.create(
                series_key=maker_key(maker), by="maker", name=maker, source=source, members=listed,
                checked_at=timezone.now(),
            )  # fmt: skip

    def _paper(self, person, title, what, name, *, text, shared):
        page, out = Image.new("RGB", (620, 877), "white"), io.BytesIO()
        ImageDraw.Draw(page).text((70, 80), text, "black", ImageFont.load_default(30), spacing=14)
        page.save(out, "PDF")
        item = Item.objects.get(title=title)
        keeping.add(item, SimpleUploadedFile(name, out.getvalue()), by=person, what=what, shared=shared)

    def _list(self, person, name, titles):
        made = Lists(person).named(name)
        put(made, Item.objects.filter(title__in=titles).order_by("pk").values_list("pk", flat=True))
        return made

    def _wishes(self, person, name, block):
        made = WishList.objects.create(owner=person, name=name, wall="rose")
        for slug, title, maker, year, count, note, most, shop in reversed(rows(block)):  # the newest comes first
            wish = Wish.objects.create(
                list=made, type=CollectionType.objects.get(slug=slug) if slug else None, title=title, maker=maker,
                year=int(year) if year else None, count=int(count), note=note, most_wanted=bool(most),
                identifier="9781250186430" if title == "A Memory Called Empire" else "",
            )  # fmt: skip
            if shop:
                name, price = shop.split(", ")
                WishLink.objects.create(wish=wish, url="https://shop.example.org/", shop=name, price=price)
        return made

    def _going(self, person, title, **how_far):
        item = Item.objects.filter(title=title).order_by("pk").first()
        Personal.objects.create(user=person, item=item, status=Status.READING, **how_far)

    def _decks(self, cards) -> None:
        decks = {
            "Artifact Deck": {
                "format": "commander", "style": "Artifacts", "note": "Needs more ways to draw cards.",
            },
            "Old friends": {"format": "custom", "format_name": "Kitchen table"},
        }  # fmt: skip
        magic = card_games.of("Magic").name
        decks = {
            name: bundles.start(named("decks", "deck"), cards, name, said | {"game": magic}, owner=cards.owner)
            for name, said in decks.items()
        }
        for title, kind, colors, many, name, inside in rows(PLAYED):
            card = cards.items.get(title=title)
            card.copies, card.data = int(many), card.data | {"kind": kind, "colors": colors.split(", ")}
            card.save()
            if name:
                lead = "commander" if title.startswith("Breya") else ""
                bundles.put(decks[name], card, int(inside), lead)

    def _lend(self, title, owner, to, ago, *, due=None, back=None, note=""):
        today = date.today()
        item = Item.objects.filter(title=title).filter(Q(added_by=owner) | Q(owner=owner)).get()
        who = {"name": to} if isinstance(to, str) else {"borrower": to}
        Loan.objects.create(
            item=item, lent_on=today - timedelta(days=ago), note=note, **who,
            due_on=None if due is None else today + timedelta(days=due),
            returned_on=None if back is None else today - timedelta(days=back),
        )  # fmt: skip

    def _add(self, shelf, person, title, maker, year, where, **data):
        item = Item(collection=shelf, added_by=person, title=title, maker=maker)
        item.place = places.from_text(f"Home > {where}", self.family)
        item.year = int(year) if year else None
        item.series = data.pop("series", "") or ("Ghostbusters" if "Ghostbusters" in title else "")
        item.series_number = data.pop("number", "")
        item.data = {key: value for key, value in data.items() if value not in ("", [])}
        for key in ("genre", "subjects"):
            if data.get(key):
                item.data[key] = details.split(data[key])
        if item.seed % 5:
            item.store, usual = STORES[item.seed % len(STORES)]
            item.price = usual + item.seed % 7 + 0.5
            item.acquired_on = date.today() - timedelta(days=item.seed % 1500)
            if data.get("pieces"):  # which a set's price goes by
                item.price = round(data["pieces"] * 0.09) + 0.99
        if title == "The Princess Bride":
            item.copies = 2
        if title == "Dune":  # both of them have it
            item.identifier = "9780441013593"
            item.data |= {"publisher": "Ace", "language": "English"}
        if title == "Dune" and person.username == "alex":
            item.condition, item.acquired_on = "worn", date(2009, 6, 14)
            item.price, item.store, item.notes = (
                4,
                "Library sale",
                "Found at a library sale. Someone's margin notes in chapter 3.",
            )
        if title in WORTH:
            item.value, item.valued_on = WORTH[title], date.today() - timedelta(days=40)
        item.save()
        # Not all on one day, so that a few of them are new.
        Item.objects.filter(pk=item.pk).update(added_at=timezone.now() - timedelta(days=item.seed % 400))
        return item
