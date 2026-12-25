"""The coin books that come with HoardStuff: which years and mints there are of a coin, as a shop's folder has them.

Written by us from plain facts, not copied from anyone's catalogue (docs/integrations.md, "Sports cards, coins and
stamps"). Only what was made for circulation, plus rarities that people look for, which stand beside the book and don't
count. `slots.py` reads the lines, which are written the way someone writes their own:

    1909-1958 P D S          a row: each of these years at each of these mints
    1909-S VDB               one coin: its year, its mint, and what sets it apart
    ? 1955 doubled die       a rarity, beside the book
    2006-today P D           goes on by itself: a year after CHECKED is there but doesn't count yet
    1999 P D | Delaware      a design, when a year has several. A face value and a country can follow

Only a coin whose design and mints have been the same for years may go on by itself. A new design, a coin that ends
and a country that joins the euro are for people to look up, once a year: scripts/check_coins.py says when and what.

A P is only on a coin where the line says 1943-P, or from the year `marked_from` on.

A key is stored with each book that someone started, so never rename one, and never change what a line says of a coin
that was there: what someone left out is known by it. No stamps: every catalogue's numbers are its publisher's."""

from dataclasses import dataclass
from functools import cache

from django.utils.translation import gettext_noop as _

CHECKED = 2026  # the last year whose coins someone looked up. docs/development.md, "Coins of a new year"
US = "United States"  # not shown


@dataclass(frozen=True)
class Printed:
    key: str
    name: str
    coin: str  # what one of these is called
    face_value: str
    lines: str
    known_by: tuple[str, ...] = ()  # words in a title that say it is one of these
    maker: str = US
    marked_from: int = 0  # the year Philadelphia began to put a P on it. 0 when it never did
    group: str = _("United States")


def _designs(year_and_mints: str, names: str) -> str:
    """A line for each of these designs."""
    return "\n".join(f"{year_and_mints} | {name.strip()}" for name in names.split(","))


# Names, stored with what people add: the same in every language. What a whole book is called is marked.
# not shown from here
STATES = "\n".join(
    _designs(f"{year} P D", names)
    for year, names in {
        1999: "Delaware, Pennsylvania, New Jersey, Georgia, Connecticut",
        2000: "Massachusetts, Maryland, South Carolina, New Hampshire, Virginia",
        2001: "New York, North Carolina, Rhode Island, Vermont, Kentucky",
        2002: "Tennessee, Ohio, Louisiana, Indiana, Mississippi",
        2003: "Illinois, Alabama, Maine, Missouri, Arkansas",
        2004: "Michigan, Florida, Texas, Iowa, Wisconsin",
        2005: "California, Minnesota, Oregon, Kansas, West Virginia",
        2006: "Nevada, Nebraska, Colorado, North Dakota, South Dakota",
        2007: "Montana, Washington, Idaho, Wyoming, Utah",
        2008: "Oklahoma, New Mexico, Arizona, Alaska, Hawaii",
        2009: "District of Columbia, Puerto Rico, Guam, American Samoa, U.S. Virgin Islands, Northern Mariana Islands",
    }.items()
)
PARK_NAMES = {
    2010: "Hot Springs, Yellowstone, Yosemite, Grand Canyon, Mount Hood",
    2011: "Gettysburg, Glacier, Olympic, Vicksburg, Chickasaw",
    2012: "El Yunque, Chaco Culture, Acadia, Hawaii Volcanoes, Denali",
    2013: "White Mountain, Perry's Victory, Great Basin, Fort McHenry, Mount Rushmore",
    2014: "Great Smoky Mountains, Shenandoah, Arches, Great Sand Dunes, Everglades",
    2015: "Homestead, Kisatchie, Blue Ridge Parkway, Bombay Hook, Saratoga",
    2016: "Shawnee, Cumberland Gap, Harpers Ferry, Theodore Roosevelt, Fort Moultrie",
    2017: "Effigy Mounds, Frederick Douglass, Ozark Riverways, Ellis Island, George Rogers Clark",
    2018: "Pictured Rocks, Apostle Islands, Voyageurs, Cumberland Island, Block Island",
    2019: "Lowell, American Memorial Park, War in the Pacific, San Antonio Missions, River of No Return",
    2020: "American Samoa, Weir Farm, Salt River Bay, Marsh-Billings-Rockefeller, Tallgrass Prairie",
    2021: "Tuskegee Airmen",
}
PARKS = "\n".join(_designs(f"{year} P D", names) for year, names in PARK_NAMES.items())
PARKS += "\n" + "\n".join(_designs(f"? {year} W", PARK_NAMES[year]) for year in (2019, 2020))
WOMEN = "\n".join(
    _designs(f"{year} P D", names)
    for year, names in {
        2021: "Crossing the Delaware",
        2022: "Maya Angelou, Sally Ride, Wilma Mankiller, Nina Otero-Warren, Anna May Wong",
        2023: "Bessie Coleman, Edith Kanakaole, Eleanor Roosevelt, Jovita Idar, Maria Tallchief",
        2024: "Pauli Murray, Patsy Takemoto Mink, Mary Edwards Walker, Celia Cruz, Zitkala-Sa",
        2025: "Ida B. Wells, Juliette Gordon Low, Vera Rubin, Stacey Park Milbern, Althea Gibson",
    }.items()
)
PRESIDENTS = "\n".join(
    _designs(f"{year} P D", names)
    for year, names in {
        2007: "George Washington, John Adams, Thomas Jefferson, James Madison",
        2008: "James Monroe, John Quincy Adams, Andrew Jackson, Martin Van Buren",
        2009: "William Henry Harrison, John Tyler, James K. Polk, Zachary Taylor",
        2010: "Millard Fillmore, Franklin Pierce, James Buchanan, Abraham Lincoln",
        2011: "Andrew Johnson, Ulysses S. Grant, Rutherford B. Hayes, James Garfield",
        2012: "Chester Arthur, Grover Cleveland first term, Benjamin Harrison, Grover Cleveland second term",
        2013: "William McKinley, Theodore Roosevelt, William Howard Taft, Woodrow Wilson",
        2014: "Warren G. Harding, Calvin Coolidge, Herbert Hoover, Franklin D. Roosevelt",
        2015: "Harry S. Truman, Dwight D. Eisenhower, John F. Kennedy, Lyndon B. Johnson",
        2016: "Richard M. Nixon, Gerald R. Ford, Ronald Reagan",
        2020: "George H.W. Bush",
    }.items()
)

UNITED_STATES = [
    Printed(
        "us-cent-indian", _("Flying Eagle and Indian Head cents, 1856 to 1909"), "Indian Head cent", "1 cent",
        """
        ? 1856
        1857-1907 P
        1908-1909 P S
        ? 1864 L on ribbon
        ? 1873 doubled Liberty
        """,
        ("indian", "flying eagle"),
    ),
    Printed(
        "us-cent-wheat", _("Lincoln wheat cents, 1909 to 1958"), "Lincoln cent", "1 cent",
        """
        1909 P S VDB
        1909-1910 P S
        1911-1920 P D S
        1921 P S
        1922 D
        1923 P S
        1924-1931 P D S
        1932-1934 P D
        1935-1955 P D S
        1956-1958 P D
        ? 1917 doubled die
        ? 1922 no D
        ? 1936 doubled die
        ? 1943 P D S bronze
        ? 1944 P D S steel
        ? 1944-D D over S
        ? 1955 doubled die
        """,
        ("lincoln", "wheat"),
    ),
    Printed(
        "us-cent-memorial", _("Lincoln Memorial cents, 1959 to 2008"), "Lincoln cent", "1 cent",
        """
        1959-1964 P D
        1965-1967 P
        1968-1974 P D S
        1975-2008 P D
        ? 1960 P D small date
        ? 1969-S doubled die
        ? 1970-S small date
        ? 1972 doubled die
        ? 1983 doubled die
        ? 1984 doubled ear
        ? 1992 P D close AM
        ? 1995 doubled die
        ? 1998 wide AM
        ? 1999 wide AM
        ? 2000 wide AM
        """,
        ("lincoln", "memorial"),
    ),
    Printed(
        "us-cent-shield", _("Lincoln Bicentennial and Shield cents, 2009 to 2025"), "Lincoln cent", "1 cent",
        _designs("2009 P D", "Birthplace, Formative Years, Professional Life, Presidency")
        + """
        2010-2016 P D
        2017-P
        2017 D
        2018-2025 P D
        ? 2019 W
        """,
        ("lincoln", "shield", "bicentennial"),
    ),
    Printed(
        "us-nickel-shield", _("Shield nickels, 1866 to 1883"), "Shield nickel", "5 cents",
        """
        1866 P with rays
        1867 P with rays
        1867-1876 P
        1879-1883 P
        ? 1883 3 over 2
        """,
        ("shield",),
    ),
    Printed(
        "us-nickel-liberty", _("Liberty Head nickels, 1883 to 1912"), "Liberty Head nickel", "5 cents",
        """
        1883 P no cents
        1883-1911 P
        1912 P D S
        ? 1913
        """,
        ("liberty", "v nickel"),
    ),
    Printed(
        "us-nickel-buffalo", _("Buffalo nickels, 1913 to 1938"), "Buffalo nickel", "5 cents",
        """
        1913 P D S type 1
        1913 P D S type 2
        1914-1920 P D S
        1921 P S
        1923 P S
        1924-1929 P D S
        1930 P S
        1931 S
        1934 P D
        1935-1937 P D S
        1938 D
        ? 1916 doubled die
        ? 1918-D 8 over 7
        ? 1935 doubled die
        ? 1936-D 3 1/2 legs
        ? 1937-D 3 legs
        ? 1938-D D over S
        """,
        ("buffalo", "indian head"),
    ),
    Printed(
        "us-nickel-jefferson", _("Jefferson nickels, 1938 to today"), "Jefferson nickel", "5 cents",
        """
        1938-1941 P D S
        1942 P D
        1942-P silver
        1942-S silver
        1943-P
        1943 D S
        1944-P
        1944 D S
        1945-P
        1945 D S
        1946-1949 P D S
        1950 P D
        1951-1954 P D S
        1955-1964 P D
        1965-1967 P
        1968-1970 D S
        1971-2003 P D
        2004 P D | Peace Medal
        2004 P D | Keelboat
        2005 P D | Bison
        2005 P D | Ocean in View
        2006-today P D
        ? 1939 doubled Monticello
        ? 1943 3 over 2
        ? 1949-D D over S
        """,
        ("jefferson",), marked_from=1980,
    ),
    Printed(
        "us-dime-barber", _("Barber dimes, 1892 to 1916"), "Barber dime", "10 cents",
        """
        1892-1893 P O S
        1894 P O
        1895-1903 P O S
        1904 P S
        1905 P O S
        1906-1909 P D O S
        1910-1912 P D S
        1913 P S
        1914 P D S
        1915-1916 P S
        ? 1894 S
        """,
        ("barber",),
    ),
    Printed(
        "us-dime-mercury", _("Mercury dimes, 1916 to 1945"), "Mercury dime", "10 cents",
        """
        1916-1920 P D S
        1921 P D
        1923 P S
        1924-1929 P D S
        1930 P S
        1931 P D S
        1934 P D
        1935-1945 P D S
        ? 1942 P D 2 over 1
        ? 1945-S micro S
        """,
        ("mercury", "winged liberty"),
    ),
    Printed(
        "us-dime-roosevelt", _("Roosevelt dimes, 1946 to 2025"), "Roosevelt dime", "10 cents",
        """
        1946-1955 P D S
        1956-1964 P D
        1965-1967 P
        1968-2025 P D
        ? 1982 no P
        ? 1996 W
        """,
        ("roosevelt",), marked_from=1980,
    ),
    Printed(
        "us-quarter-barber", _("Barber quarters, 1892 to 1916"), "Barber quarter", "25 cents",
        """
        1892-1903 P O S
        1904 P O
        1905 P O S
        1906 P D O
        1907-1909 P D O S
        1910 P D
        1911 P D S
        1912 P S
        1913-1915 P D S
        1916 P D
        """,
        ("barber",),
    ),
    Printed(
        "us-quarter-standing", _("Standing Liberty quarters, 1916 to 1930"), "Standing Liberty quarter", "25 cents",
        """
        1916 P
        1917 P D S type 1
        1917 P D S type 2
        1918-1920 P D S
        1921 P
        1923 P S
        1924 P D S
        1925 P
        1926-1929 P D S
        1930 P S
        ? 1918-S 8 over 7
        """,
        ("standing liberty",),
    ),
    Printed(
        "us-quarter-washington", _("Washington quarters, 1932 to 1998"), "Washington quarter", "25 cents",
        """
        1932 P D S
        1934 P D
        1935-1937 P D S
        1938 P S
        1939-1948 P D S
        1949 P D
        1950-1954 P D S
        1955-1964 P D
        1965-1967 P
        1968-1974 P D
        1976-1998 P D
        ? 1934 doubled die
        ? 1937 doubled die
        ? 1943 P S doubled die
        ? 1950-D D over S
        ? 1950-S S over D
        """,
        ("washington",), marked_from=1980,
    ),
    Printed(
        "us-quarter-states", _("State and territory quarters, 1999 to 2009"), "State quarter", "25 cents",
        STATES + "\n? 2004-D extra leaf high | Wisconsin\n? 2004-D extra leaf low | Wisconsin",
        ("state", "territory", "territories"), marked_from=1980,
    ),
    Printed(
        "us-quarter-parks", _("America the Beautiful quarters, 2010 to 2021"), "America the Beautiful quarter",
        "25 cents", PARKS, ("america the beautiful", "national park"), marked_from=1980,
    ),
    Printed(
        "us-quarter-women", _("Crossing the Delaware and American Women quarters, 2021 to 2025"),
        "American Women quarter", "25 cents", WOMEN, ("american women", "crossing the delaware"), marked_from=1980,
    ),
    Printed(
        "us-half-barber", _("Barber half dollars, 1892 to 1915"), "Barber half dollar", "50 cents",
        """
        1892-1905 P O S
        1906-1908 P D O S
        1909 P O S
        1910 P S
        1911-1913 P D S
        1914 P S
        1915 P D S
        """,
        ("barber",),
    ),
    Printed(
        "us-half-walking", _("Walking Liberty half dollars, 1916 to 1947"), "Walking Liberty half dollar", "50 cents",
        """
        1916 P D S
        1917 P
        1917 D S mark on the front
        1917 D S mark on the back
        1918-1921 P D S
        1923 S
        1927-1928 S
        1929 D S
        1933 S
        1934-1937 P D S
        1938 P D
        1939 P D S
        1940 P S
        1941-1946 P D S
        1947 P D
        """,
        ("walking liberty",),
    ),
    Printed(
        "us-half-franklin", _("Franklin half dollars, 1948 to 1963"), "Franklin half dollar", "50 cents",
        """
        1948 P D
        1949 P D S
        1950 P D
        1951-1954 P D S
        1955-1956 P
        1957-1963 P D
        """,
        ("franklin",),
    ),
    Printed(
        "us-half-kennedy", _("Kennedy half dollars, 1964 to 2025"), "Kennedy half dollar", "50 cents",
        """
        1964 P D
        1965-1967 P
        1968-1970 D
        1971-1974 P D
        1976-2025 P D
        ? 1974-D doubled die
        """,
        ("kennedy",), marked_from=1980,
    ),
    Printed(
        "us-dollar-morgan", _("Morgan dollars, 1878 to 1921"), "Morgan dollar", "1 dollar",
        """
        1878 P CC S
        1879-1885 P CC O S
        1886-1888 P O S
        1889-1893 P CC O S
        1894 P O S
        1895 O S
        1896-1904 P O S
        1921 P D S
        ? 1878 8 tail feathers
        ? 1878 7 over 8 tail feathers
        ? 1895
        ? 1901 doubled die
        """,
        ("morgan",),
    ),
    Printed(
        "us-dollar-peace", _("Peace dollars, 1921 to 1935"), "Peace dollar", "1 dollar",
        """
        1921 P
        1922-1923 P D S
        1924-1925 P S
        1926-1927 P D S
        1928 P S
        1934 P D S
        1935 P S
        """,
        ("peace",),
    ),
    Printed(
        "us-dollar-eisenhower", _("Eisenhower and Anthony dollars, 1971 to 1999"), "Dollar", "1 dollar",
        """
        1971-1974 P D | Eisenhower
        1976 P D type 1 | Eisenhower
        1976 P D type 2 | Eisenhower
        1977-1978 P D | Eisenhower
        1979-1981 P D S | Susan B. Anthony
        1999 P D | Susan B. Anthony
        ? 1979 wide rim | Susan B. Anthony
        """,
        ("eisenhower", "anthony", "ike"), marked_from=1979,
    ),
    Printed(
        "us-dollar-native", _("Sacagawea and Native American dollars, 2000 to today"), "Sacagawea dollar", "1 dollar",
        """
        2000-today P D
        ? 2000 P Cheerios
        ? 2000 P wounded eagle
        """,
        ("sacagawea", "native american", "golden dollar"), marked_from=1980,
    ),
    Printed(
        "us-dollar-presidents", _("Presidential dollars, 2007 to 2020"), "Presidential dollar", "1 dollar",
        PRESIDENTS, ("presidential", "president"), marked_from=1980,
    ),
    # These coins have five face values between them, so each line says its own.
    Printed(
        "us-2026", _("Coins of the 250th year, 2026"), "", "",
        """
        2026 P D | Jefferson nickel | 5 cents
        2026 P D | Emerging Liberty dime | 10 cents
        2026 P D | Mayflower Compact quarter | 25 cents
        2026 P D | Revolutionary War quarter | 25 cents
        2026 P D | Declaration of Independence quarter | 25 cents
        2026 P D | Constitution quarter | 25 cents
        2026 P D | Gettysburg Address quarter | 25 cents
        2026 P D | Enduring Liberty half dollar | 50 cents
        """,
        marked_from=1980,
    ),
]  # fmt: skip

EURO_COUNTRIES = (
    "Andorra, Austria, Belgium, Bulgaria, Croatia, Cyprus, Estonia, Finland, France, Germany, Greece, Ireland, Italy, "
    "Latvia, Lithuania, Luxembourg, Malta, Monaco, Netherlands, Portugal, San Marino, Slovakia, Slovenia, Spain, "
    "Vatican City"
).split(", ")
EURO_VALUES = ("1 cent", "2 cents", "5 cents", "10 cents", "20 cents", "50 cents", "1 euro", "2 euros")
EUROS = [
    Printed(
        "euro", _("Euro coins, one of each country and value"), "", "",
        "\n".join(f"| {value} | {value} | {country}" for country in EURO_COUNTRIES for value in EURO_VALUES),
        maker="", group=_("Euro"),
    ),
]  # fmt: skip

BOOKS = [*UNITED_STATES, *EUROS]


@cache
def by_key() -> dict[str, Printed]:
    return {book.key: book for book in BOOKS}
