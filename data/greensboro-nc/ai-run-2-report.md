# Lark AI run report: 2026-12-21, model claude-haiku-5-5

October-style research method (one focused search job per interest, then per town), cheaper model.

## Totals

| | Run 1 (Dec 21, broad themes) | Run 2 (Dec 21, October-style) |
|---|---|---|
| Model | claude-haiku-5-5 | claude-haiku-5-5 |
| Search jobs (AI requests) | 5 broad topics (5 requests) | 19 focused jobs (19 requests) |
| Web searches | 28 | 113 |
| Tokens in / out | 403,233 / 28,821 | 1,695,452 / 83,361 |
| Cost (computed from published prices) | not recorded | $1.34 |
| Candidates found | 27 | 75 |
| Passed the page check | 7 | 21 |
| Rejected (kept in the unverified report) | 17 | 54 |
| Different kinds of things kept | 7 | 14 |
| Different places/organizers kept | 7 | 19 |
| October kinds covered by this run's kept picks | 1 of 34 | 6 of 34 |
| October kinds in the whole feed after the run | 9 of 34 | 11 of 34 |
| Stopped early? | no | no |

Budgets for this run: 140 searches, 2,000,000 input tokens, 150,000 output tokens.

## October kinds: covered vs. missing (this run's kept picks)

Covered: martial arts trial, parkrun or group run, trivia or music bingo, book club, film screening, live music

Missing: fencing, welding, woodworking, pottery, baking or cooking class, weaving or fiber arts, improv or comedy class, open mic, pickleball, boot camp or outdoor workout, table tennis, chess, mahjong, tabletop role-playing, game night, public speaking, lecture or talk, tech or AI meetup, art opening or art night, tasting, pop-up or market, festival, history tour, choir or ensemble, theatre, author event, content or creative studio, volunteering

## Side by side: October list vs. run 1 vs. run 2

October = the hand-made ChatGPT list (Oct 16-22 and Oct 28, 2026, 128 searches, selective checking, used Eventbrite/Meetup/Facebook). Only the entries visible in this chat are listed here; the full recovered list (122 entries) wasn't available for this report.
Run 1 and run 2 = what passed Lark's page check. "Rejected" items are in ai-unverified.json, not the feed.

| Kind | October | Run 1 (broad, 28 searches) | Run 2 (October-style, 113 searches) | Run 2 rejected (not in feed) |
|---|---|---|---|---|
| Martial arts | Gracie Barra BJJ free trial, Adonai BJJ open mat, kickboxing first class free | none | Institute of Human Combat gi + no-gi open mats (Sat), Davidson County BJJ Sunday open mat | 4 free-trial classes (Battle Born, Gracie Barra HP, Konquer Muay Thai, Cloud Forest): no date or weekday; Winston-Salem Jiu-Jitsu open mat: weekday check |
| Other sports | Fencing, pickleball clinic, table tennis | Intro to Pickleball (YMCA) | none | none |
| Running / fitness | Parkrun 5K, boot camp, Yokai Run Club | none | Creekside parkrun, B-Town Run Club, Oden Brewing, SaySo Coffee, Bailey Park, Fiddlin' Fish, Downtown Greenway run clubs, New Year 5K/10K/half | Yokai Run Club (x3), Blacc Thumb (x2), Clemmons, Forsyth long run, Rock Runners trail run, Resolution Run 5K, Chilly Willy |
| Making things | Welding intro, woodworking, cookie baking, weaving, pottery, content studio | none | Marshall Muse: beginner stained glass (Jan 4), beginner watercolor (Tue) | Forge Makerspace: MIG welding intro, wheel-thrown pottery, raku pottery social; Sawtooth watercolor; holiday craft market |
| Performing | Greensboro Laughs improv, Oden open mic, open rehearsal, Rocky Horror, Toastmasters | Karaoke (Chemistry), Comedy Zone stand-up | none | Idiot Box open mic + improv shows + NYE show, Creative Greensboro adult improv class, Oden open mic, Next Door comedy open mic |
| Games / clubs | Chess club, mahjong, Dice After Dark RPG, game night, music bingo, book club | none | Trivia x3 (SouthEnd, Bright Penny, Krafty Sloth), music bingo (Radar), Book Sleuths book club | Chess x4 (Greensboro Chess Club, B&N casual chess, Knights of Vandalia), poker x2 (The O, Rock n' Roll Poker), D&D Adventurers League, Lorcana x2, trivia x4 |
| Learning / tech | UNCG AI showcase, bioethics series, Kurin lecture, curator talk | none | none | Triad Dev Connect, Together We Collab |
| Outdoors | (parkrun) | Piedmont Trail hike | New Year's Day hike at Hanging Rock | Piedmont Hiking and Outing Club |
| Music / shows | Jacob Collier, bluegrass, Horn Choir, Sedaris | none | Stock and Grain live show, "Elf" screening (Carolina Theatre) | DJ Logic, Michael Chaney Band, Jake Xerxes Fussell, Social Saturdays DJs |
| Festivals / one-offs | Medieval festival, food fest, art night, pop-up | none | none | Noon Year's Eve, Wise Man NYE party |
| Watching pro sports | none | Hockey, basketball | none (skipped by the new rule) | none |

## Notes (Claude's reading of the data, for review)

- Same cheap model, new method: candidates 27 to 75, kept 7 to 21, kinds 7 to 14, places 7 to 19. The method was a large part of the problem.
- The search now FINDS most October kinds (BJJ trials, welding, pottery, improv, chess, poker, D&D, tech meetups), but many fail the page check. The bottleneck has moved from discovery to verification.
- Rejections that look like real events failing the check, by pattern:
  - 12 "page didn't load (403)" from oazis.app, plus city and library sites that block bots.
  - 12 "weekday doesn't match": gym and club schedule pages laid out as grids or tables, where the weekday isn't directly above each class name.
  - 4 "no date or weekday": free trial classes that are available any day by booking. Lark's event model needs a date or weekday.
  - 8 "no date in the event's own listing": several are downtowngreensboro.org "/do/" pages (Forge Makerspace welding, raku pottery).
- Input tokens reached 1.70M of the 2.0M budget, so the budget was close to binding.
- Cost was $1.34 at published prices (Haiku 5.5 small-prompt rate, since each request stayed under 100k tokens; 113 searches at $10/1,000 = $1.13 of it). Check against the Anthropic console.

## Every kept event (passed the page check, now in the feed)

| When | Start | Event | Place (town) | Cost | Kind | Flags | Link |
|---|---|---|---|---|---|---|---|
| 2026-12-21 | 19:00 | Elf – Carolina Classic Holiday Film | Carolina Theatre of Greensboro (Greensboro) | ? | holiday film screening |  | https://calendar.theacgg.org/ |
| 2026-12-22 | 14:00 | Book Sleuths mystery book club | Forsyth County Public Library, Post Road Branch (Winston-Salem) | ? | book club | solo-ok | https://www.forsythpl.org/event/17552747 |
| 2026-12-23 | 19:00 | Weekly Trivia Night at Bright Penny Brewing | Bright Penny Brewing (Mebane) | ? | pub trivia night |  | https://www.alamancepop.com/ |
| 2026-12-24 | 19:00 | Music Trivia Night at Krafty Sloth Taphouse | Krafty Sloth Taphouse (Burlington) | ? | music trivia night |  | https://www.alamancepop.com/ |
| 2026-12-26 | ? | Stock and Grain live show | Stock and Grain, 275 N Elm St (High Point) | ? | live music night |  | https://allevents.in/high-point-nc/concerts |
| 2027-01-01 | 10:00 | New Year's Day Hike at Hanging Rock | Hanging Rock State Park (Danbury) | ? | group hike | solo-ok | https://phoc.club/ |
| 2027-01-04 | ? | Adult Stained Glass (Beginner) Class | Marshall Muse Gallery (Greensboro) | ? | stained glass class | beginner solo-ok | https://www.themarshallmusegallery.com/adults-art-classes |
| 2027-01-09 | ? | New Year 5K, 10K & 13.1M | Winston-Salem (race start not confirmed) (Winston-Salem) | ? | 5K or half race | solo-ok | https://runsesh.com/races/north-carolina/winston-salem/ |
| every Monday | ? | Run Like a Fish group run | Fiddlin' Fish Brewing Company (Winston-Salem) | ? | group run | solo-ok | https://fiddlinfish.com/ |
| every Saturday | ? | Open mat (gi), Institute of Human Combat | Institute of Human Combat (Greensboro) | ? | bjj open mat | beginner solo-ok | https://www.instituteofhumancombat.com/classes-1 |
| every Saturday | ? | The Run Club: Drink Coffee, Eat Miles | SaySo Coffee (Winston-Salem) | Free | group run | beginner solo-ok | https://sweatpals.com/event/the-run-club-in-the-morning-a3 |
| every Saturday | ? | Creekside parkrun | Creekside Park (Archdale) | Free | parkrun 5k | solo-ok | https://findarace.com/us/parkrun/creekside-parkrun |
| every Saturday | 11:00 | No Gi Open Mat | Institute of Human Combat (Greensboro) | ? | bjj open mat | beginner solo-ok | https://www.instituteofhumancombat.com/brazilian-jiu-jitsu |
| every Saturday | 15:00 | Music Bingo with Trivia Knights | Radar Brewing Company (Winston-Salem) | ? | music bingo | solo-ok | https://www.radarbrewingcompany.com/events-activities |
| every Sunday | 14:00 | Sunday Gi Open Mat | Davidson County BJJ & Section 8 MMA (Greensboro) | ? | bjj open mat | solo-ok | https://jiujitsuauthority.com/jiu-jitsu-gyms/north-carolina/greensboro/davidson-county-bjj-section-8-mma-6960/ |
| every Thursday | ? | The Run Club at Bailey Park | Bailey Park (Winston-Salem) | ? | group run | solo-ok | https://sweatpals.com/event/the-run-club-at-bailey-park/2026-10-15 |
| every Thursday | 18:00 | Downtown Greenway Run Club | LoFi Park, Downtown Greenway (Greensboro) | ? | group run | solo-ok | https://www.downtowngreensboro.org/post/weekly-recurring-events-in-downtown-greensboro |
| every Tuesday | ? | B-Town Run Club | Fleet Feet Burlington (Burlington) | Free | group run | beginner solo-ok | https://www.fleetfeet.com/s/greensboro/training/b-town-run-club |
| every Tuesday | ? | Adult Watercolor Class (Beginner) | Marshall Muse Gallery (Greensboro) | ? | watercolor class | beginner solo-ok | https://www.themarshallmusegallery.com/adults-art-classes |
| every Tuesday | 18:00 | Oden Brewing Run Club | Oden Brewing (Greensboro) | ? | group run | solo-ok | https://www.greensboroinsider.com/best-run-clubs-in-greensboro-nc-2026-guide/ |
| every Tuesday | 19:00 | Tuesday Trivia at SouthEnd Brewing | SouthEnd Brewing Co. (Greensboro) | Free | pub trivia | solo-ok | https://www.downtowngreensboro.org/event/trivia-night-at-southend/2685/ |

## Every rejected candidate and why (NOT in the feed)

- 17 x page didn't load
- 12 x weekday next to the event's name doesn't match
- 8 x event name isn't on the page
- 8 x no date in the event's own listing
- 4 x no date or weekday
- 3 x the date next to the event's name is a different date
- 1 x page shows one date, not a weekly event
- 1 x date isn't in the next three weeks

| Event | Place | Date / weekday | Reason | Link |
|---|---|---|---|---|
| Thursday Open Mic (stand-up comedy) | The Idiot Box Comedy Club | Thursday | weekday next to the event's name doesn't match | https://idiotboxers.com/ |
| Saturday Improv Shows | The Idiot Box Comedy Club | Saturday | event name isn't on the page | https://idiotboxers.com/ |
| Adult Improv Class | Creative Greensboro, Greensboro Cultural Center | Wednesday | page shows one date, not a weekly event | https://calendar.theacgg.org/item/13794-Adult-Improv-Class |
| Open mat, Institute of Human Combat | Institute of Human Combat | Friday | weekday next to the event's name doesn't match | https://www.instituteofhumancombat.com/classes-1 |
| Friday open mat, Winston Salem Jiu-Jitsu | Winston Salem Jiu-Jitsu (3748 Reynolda Road) | Friday | weekday next to the event's name doesn't match | https://winstonsalemjiujitsu.com/ |
| Free trial class, Battle Born BJJ and MMA | Battle Born BJJ and MMA (3798 Samet Dr) | ? | no date or weekday | https://battlebornbjjandmma.com/ |
| Free intro to jiu-jitsu for women, Gracie Barra High Point | Gracie Barra High Point (5824 Samet Drive) | ? | no date or weekday | https://graciebarra.com/gb-high-point-nc/classes/jiu-jitsu-for-women/ |
| Free muay thai trial session, Konquer Thai Boxing | Konquer Thai Boxing (4647 W Market St) | ? | no date or weekday | https://konquer-thaiboxing.com/ |
| Free first martial arts class, Cloud Forest | Cloud Forest (719 W Gate City Blvd E) | ? | no date or weekday | https://traincloudforest.com/ |
| Yokai Run Club (with Buffalo Creek Run Club) | Yokai | Wednesday | event name isn't on the page | https://www.downtowngreensboro.org/event/run-club/7447/ |
| Blacc Thumb Sunday Run Club | Blacc Thumb | 2026-12-27 | page didn't load (HTTP 403) | https://oazis.app/en/event/run-club-greensboro-2026-12-20 |
| Clemmons Run Club: The Saturday Roasters | Fleet Feet Clemmons | Saturday | weekday next to the event's name doesn't match | https://www.fleetfeet.com/s/winston-salem/training/clemmons-run-club |
| Forsyth Saturday Long Run | Salem Lake Greenway | Saturday | weekday next to the event's name doesn't match | https://forsythrunbikeclub.com/ |
| Friday Poker Night at The O | The O | Friday | weekday next to the event's name doesn't match | https://theogreensboro.com/ |
| Monday Poker Night with Rock n' Roll Poker League | Carolina Ale House Weston | Monday | page didn't load (HTTP 403) | https://www.carolinaalehouse.com/events/poker-night |
| Wednesday Rated Chess Tournament Night | Lewis Recreation Center | Wednesday | weekday next to the event's name doesn't match | http://www.greensborochess.org/contact |
| Friday Free Casual Chess at Barnes & Noble | Barnes & Noble, Friendly Center | Friday | weekday next to the event's name doesn't match | http://www.greensborochess.org/kids |
| Social Saturdays club night with DJs | The Hendrxx | 2026-12-26 | page didn't load (HTTP 403) | https://oazis.app/en/event/social-saturdays-every-saturday-hendrxx |
| DJ Logic and Shakedown | The Pyrle | 2026-12-31 | no date in the event's own listing | https://www.songkick.com/metro-areas/21752-us-greensboro |
| A Very Funny New Year's Eve! | The Idiot Box Comedy Club | 2026-12-31 | page didn't load (HTTP 403) | https://oazis.app/en/event/greensboro-laughs-improv-comedy-greensboro-2027-01-08 |
| Introduction to Wheel Thrown Pottery | The Forge Makerspace | 2026-12-29 | the date next to the event's name is a different date | https://www.downtowngreensboro.org/go/the-forge-makerspace |
| Holiday Art & Craft Market (upstairs Community Gallery) | Marshall Muse Gallery | 2026-12-21 | no date in the event's own listing | https://www.downtowngreensboro.org/do/holiday-art-and-craft-market--the-marshall-muse-gallery |
| Triad Dev Connect | Flywheel Coworking (500 W 5th St, Winston-Salem) | 2026-12-30 | event name isn't on the page | https://www.flywheelwinstonsalem.com/events/ |
| Together We Collab: Small Business Edition | Fortified Dreams Property Solutions (229 S Elm St) | 2026-12-22 | event name isn't on the page | https://www.downtowngreensboro.org/do/together-we-collab-small-business-edition-2026 |
| Piedmont Hiking and Outing Club Piedmont Trail hike | Piedmont Trail | 2027-01-02 | no date in the event's own listing | https://phoc.club/ |
| Downtown Greenway Run & Walk Club | LoFi Park, Downtown Greenway | 2026-12-31 | page didn't load (HTTP 403) | https://www.greensboro-nc.gov/departments/parks-recreation/trails-greenways/greenways/downtown-greenway-calendar |
| Fleet Feet Rock Runners free group trail run (Jamestown Park) | Jamestown Park | Thursday | weekday next to the event's name doesn't match | https://www.fleetfeet.com/s/greensboro/training |
| Saturday No-Gi Open Mat | Institute of Human Combat | Saturday | weekday next to the event's name doesn't match | https://www.instituteofhumancombat.com/brazilian-jiu-jitsu |
| Sunday Evening Run Club | Blacc Thumb | Sunday | page didn't load (HTTP 403) | https://oazis.app/en/event/run-club-greensboro-2026-12-20 |
| Wednesday Run Club (Yokai and Buffalo Creek) | Yokai | Wednesday | event name isn't on the page | https://www.downtowngreensboro.org/event/run-club/7447/ |
| Open Mic Comedy at Next Door | Next Door Beer Bar & Bottle Shop | 2026-12-23 | page didn't load (HTTP 403) | https://oazis.app/en/event/open-mic-at-next-door-greensboro |
| Tuesday Pub Trivia | Fiddlin' Fish Brewing Company | Tuesday | page didn't load (HTTP 403) | https://oazis.app/en/event/trivia-night-at-fiddlin-fish-brewing-company |
| Resolution Run 5K (pajama fun run) | Fleet Feet Greensboro | 2026-12-31 | event name isn't on the page | https://runsignup.com/Race/NC/Greensboro/ResolutionRunFleetfeetgreensboro |
| Chilly Willy Half Marathon, 10K & 5K | Winston-Salem (venue not confirmed) | 2027-01-03 | page didn't load (HTTP 403) | https://www.runningintheusa.com/classic/list/5k/winston-salem-nc/upcoming/sort-by-name |
| Team trivia at Little Brother Brewing | Little Brother Brewing | Wednesday | page didn't load (HTTP 403) | https://oazis.app/en/event/trivia-night-at-little-brother-brewing |
| Thursday Night Trivia at Natty Greene's | Natty Greene's Pub & Brewing Co. | Thursday | event name isn't on the page | https://www.downtowngreensboro.org/event/thursday-night-trivia-at-natty-greene%E2%80%99s/2991/ |
| Greensboro Chess Club | Lewis Recreation Center | Wednesday | page didn't load (HTTP 403) | https://www.greensboro-nc.gov/Home/Components/Calendar/Event/153576/23?backlist=%2F |
| Introduction to MIG Welding | The Forge Makerspace | 2026-12-25 | no date in the event's own listing | https://www.downtowngreensboro.org/do/introduction-to-mig-welding |
| Raku Pottery Make, Bake and Take Social | The Forge Makerspace | 2026-12-26 | no date in the event's own listing | https://www.downtowngreensboro.org/do/raku-pottery-make-bake-and-take-social |
| Noon Year's Eve Celebration | Greensboro Public Library | 2026-12-31 | page didn't load (HTTP 403) | https://library.greensboro-nc.gov/ |
| Knights of Vandalia Chess Club | Vance Chavis Lifelong Learning Branch Library | 2027-01-03 | page didn't load (HTTP 403) | https://library.greensboro-nc.gov/ |
| Trivia Night at Little Brother Brewing | Little Brother Brewing | Wednesday | page didn't load (HTTP 403) | https://oazis.app/en/event/trivia-night-at-little-brother-brewing |
| Open Mic Night at Oden Brewing | Oden Brewing Company | Sunday | weekday next to the event's name doesn't match | https://www.odenbrewing.com |
| Yokai Run Club (Run Buffalo Creek) | Yokai, 501 N Greene St | Wednesday | event name isn't on the page | https://www.downtowngreensboro.org/event/run-club/7447/ |
| Open Mat at Davidson County BJJ & Section 8 MMA | Davidson County BJJ & Section 8 MMA | Sunday | weekday next to the event's name doesn't match | https://www.section8mma.com |
| Weekly Lorcana Locals (Monday) | Molten Makerspace | 2026-12-21 | page didn't load (HTTP 403) | https://oazis.app/en/event/weekly-lorcana-locals-high-point-2026-12-21 |
| Weekly Lorcana Locals (Thursday) | Molten Makerspace | 2026-12-31 | page didn't load (HTTP 403) | https://oazis.app/en/event/weekly-lorcana-locals-high-point-2026-12-31 |
| D&D Adventurers League | Gaming Underground | 2026-12-23 | no date in the event's own listing | https://allevents.in/high-point-nc/meetups |
| Michael Chaney Band | 3815 Tinsley Dr., Suite 159 (venue not named in listing) | 2026-12-31 | no date in the event's own listing | https://allevents.in/high-point-nc/concerts |
| Fiddlin' Fish Taproom Trivia | Fiddlin' Fish Brewing Company | 2026-12-22 | the date next to the event's name is a different date | https://fiddlinfish.com/ |
| Wise Man New Year's Eve Party with DJ SK | Wise Man Brewing & Coffee Bar | 2026-12-31 | page didn't load (HTTP 403) | https://www.visitwinstonsalem.com/event/wise-man-new-years-even-2027-celebration |
| Home Portrait Watercolor Painting | Sawtooth School for Visual Art | 2027-01-04 | the date next to the event's name is a different date | https://sawtooth.org/classes-camps/adult-classes/ |
| Jake Xerxes Fussell concert | Haw River Ballroom | 2026-12-19 | date isn't in the next three weeks | https://songkick.com/metro-areas/79376-us-burlington |
| Jamestown Public Library Evening Book Club | Jamestown Public Library | 2027-01-05 | no date in the event's own listing | https://www.jamestownpubliclibrary.com/book-clubs |

## Per job: searches and results

| Job | Searches | Candidates | Kept | Cost |
|---|---|---|---|---|
| improv, acting, theatre, comedy shows and open mics | 6 | 3 | 0 | $0.071 |
| jiu jitsu and combat sports: open mats and free trial classes | 6 | 7 | 1 | $0.073 |
| fitness: group workouts, run clubs, parkrun, competitions | 6 | 10 | 6 | $0.073 |
| poker: bar league nights and tournaments; also chess and game nights | 6 | 4 | 0 | $0.071 |
| music production and DJing: beat battles, producer meetups, DJ nights | 6 | 2 | 0 | $0.071 |
| content creation, streaming, making skits: creator meetups, studio day | 6 | 2 | 0 | $0.071 |
| style and self-expression: thrift and vintage pop-ups, flash tattoo da | 6 | 3 | 2 | $0.072 |
| cooking and baking classes, food events | 6 | 0 | 0 | $0.071 |
| building apps, AI, tech meetups, hackathons, startup events | 6 | 2 | 0 | $0.070 |
| science talks on the brain, consciousness, AI and longevity | 6 | 0 | 0 | $0.070 |
| outdoors: group hikes, trail events, park programs | 6 | 4 | 1 | $0.072 |
| places to meet people around 19-25, including things easy to go to alo | 6 | 6 | 1 | $0.058 |
| competitions or anything with real stakes or a challenge | 6 | 7 | 2 | $0.071 |
| making things: pottery, woodworking, welding, crafts and art classes | 6 | 2 | 0 | $0.070 |
| anything fun happening in Greensboro: its event calendars, downtown, l | 6 | 8 | 2 | $0.074 |
| anything fun happening in High Point: its event calendars, downtown, l | 6 | 5 | 1 | $0.072 |
| anything fun happening in Winston-Salem: its event calendars, downtown | 6 | 6 | 3 | $0.072 |
| anything fun happening in Burlington: its event calendars, downtown, l | 6 | 3 | 2 | $0.070 |
| anything fun happening in Jamestown: its event calendars, downtown, li | 6 | 1 | 0 | $0.070 |

## Exact search queries, in order

Within each job, the first query is the AI's opening search; later ones are its own follow-ups.

**improv, acting, theatre, comedy shows and open mics**

1. improv class Greensboro NC
2. comedy open mic Greensboro
3. Winston-Salem improv comedy show
4. theatre auditions Greensboro January 2027
5. High Point theatre acting class
6. Idiot Box Comedy Club Greensboro open mic schedule

**jiu jitsu and combat sports: open mats and free trial classes**

1. jiu jitsu open mat Greensboro NC
2. jiu jitsu free trial class High Point NC
3. Winston-Salem jiu jitsu open mat
4. boxing kickboxing free trial class Greensboro
5. Institute of Human Combat Greensboro class schedule open mat
6. Ground Control BJJ MMA Winston-Salem open mat schedule

**fitness: group workouts, run clubs, parkrun, competitions**

1. run club Greensboro NC weekly
2. jiu jitsu open mat Greensboro
3. Winston-Salem run club weekly
4. parkrun Greensboro North Carolina
5. group fitness class High Point NC
6. Burlington NC run club group workout

**poker: bar league nights and tournaments; also chess and game nights**

1. poker night Greensboro NC bar league
2. poker tournament Winston-Salem December 2026
3. chess club Greensboro NC
4. board game night High Point NC
5. Greensboro game night December 2026
6. Winston-Salem bar trivia poker night weekly schedule

**music production and DJing: beat battles, producer meetups, DJ nights**

1. beat battle Greensboro NC
2. DJ night Greensboro December 2026
3. music production workshop Winston-Salem
4. producer meetup High Point NC
5. open mic Greensboro weekly
6. The Hendrxx Greensboro Social Saturdays schedule

**content creation, streaming, making skits: creator meetups, studio days**

1. creator meetup Greensboro NC
2. makerspace Greensboro classes January 2027
3. improv comedy class Greensboro
4. podcast studio Winston-Salem event
5. Idiot Box Comedy Club Greensboro schedule improv 101 class
6. Forge Greensboro classes calendar pottery intro

**style and self-expression: thrift and vintage pop-ups, flash tattoo days, art markets**

1. vintage market pop-up Greensboro December 2026
2. flash tattoo day Greensboro
3. art market Winston-Salem December 2026
4. thrift pop-up High Point NC
5. holiday art market Greensboro NC 2026
6. art market January 2027 Greensboro Winston-Salem

**cooking and baking classes, food events**

1. cooking class Greensboro NC December 2026
2. baking class Winston-Salem January 2027
3. cooking class High Point NC
4. food event Greensboro December 2026
5. cooking class Burlington NC Jamestown
6. Reto's Kitchen open cooking class schedule

**building apps, AI, tech meetups, hackathons, startup events**

1. Greensboro tech meetup December 2026
2. Greensboro hackathon 2027
3. Triad AI meetup Winston-Salem
4. Greensboro makerspace classes January 2027
5. Greensboro startup event entrepreneurs December 2026
6. Triad Dev Connect Flywheel Coworking January 2027

**science talks on the brain, consciousness, AI and longevity**

1. Greensboro science talk brain consciousness AI January 2027
2. Greensboro Science Center talk December 2026
3. Greensboro Public Library science talk adults
4. Winston-Salem science lecture neuroscience public talk
5. High Point library science talk longevity AI
6. Triad science cafe talk brain AI Greensboro Winston-Salem 2027

**outdoors: group hikes, trail events, park programs**

1. Greensboro group hike December 2026
2. Greensboro Parks and Recreation guided hike winter 2026
3. Winston-Salem hike New Year's Day 2027
4. High Point park nature program January 2027
5. Greensboro run club trail weekly
6. Winston-Salem Forsyth County parks guided hike January 2027

**places to meet people around 19-25, including things easy to go to alone**

1. jiu jitsu open mat Greensboro
2. pottery class Greensboro NC
3. run club Greensboro weekly
4. open mic Greensboro NC December 2026
5. makerspace classes Greensboro January 2027
6. trivia night Winston-Salem December 2026

**competitions or anything with real stakes or a challenge**

1. New Year's Day 5K Greensboro 2027
2. jiu jitsu tournament Greensboro January 2027
3. chess tournament Greensboro NC December 2026
4. New Year's Day race Winston-Salem High Point 2027
5. trivia night Greensboro brewery weekly
6. Resolution Run Greensboro New Year's Eve 5K

**making things: pottery, woodworking, welding, crafts and art classes**

1. pottery class Greensboro December 2026
2. woodworking class Greensboro
3. makerspace Winston-Salem classes
4. art class High Point NC
5. welding class Greensboro NC
6. Forge Greensboro makerspace classes January 2027

**anything fun happening in Greensboro: its event calendars, downtown, library, parks, colleges, breweries and venues**

1. Greensboro events December 2026
2. Greensboro Public Library events January 2027
3. Greensboro brewery trivia open mic weekly
4. Greensboro jiu jitsu open mat
5. High Point pottery class
6. Greensboro NC run club weekly schedule

**anything fun happening in High Point: its event calendars, downtown, library, parks, colleges, breweries and venues**

1. High Point NC events December 2026
2. High Point Public Library events January 2027
3. High Point brewery trivia live music December
4. downtown High Point events winter 2026
5. High Point parks recreation classes winter 2026
6. Molten Makerspace High Point weekly events

**anything fun happening in Winston-Salem: its event calendars, downtown, library, parks, colleges, breweries and venues**

1. Winston-Salem events December 2026
2. Forsyth County Public Library events January 2027
3. Winston-Salem brewery trivia open mic weekly
4. downtown Winston-Salem New Year's Eve 2026 event
5. Wise Man Brewing Winston-Salem events calendar
6. Winston-Salem pottery painting class January 2027

**anything fun happening in Burlington: its event calendars, downtown, library, parks, colleges, breweries and venues**

1. Burlington NC events January 2027
2. Alamance County library events December 2026
3. downtown Burlington NC events December 2026
4. Burlington NC brewery trivia open mic
5. Alamance Community College events January 2027
6. Burlington Beer Works events trivia

**anything fun happening in Jamestown: its event calendars, downtown, library, parks, colleges, breweries and venues**

1. Jamestown NC events December 2026
2. Jamestown NC library events January 2027
3. Jamestown NC brewery trivia live music
4. Jamestown NC parks recreation classes
5. Jamestown Public Library NC programs January
6. Jamestown Parks and Recreation NC winter classes 2027

## Kinds and places kept

Kinds: 5k or half race, bjj open mat, book club, group hike, group run, holiday film screening, live music night, music bingo, music trivia night, parkrun 5k, pub trivia, pub trivia night, stained glass class, watercolor class

Places/organizers: Bailey Park, Bright Penny Brewing, Carolina Theatre of Greensboro, Creekside Park, Davidson County BJJ & Section 8 MMA, Fiddlin' Fish Brewing Company, Fleet Feet Burlington, Forsyth County Public Library, Post Road Branch, Hanging Rock State Park, Institute of Human Combat, Krafty Sloth Taphouse, LoFi Park, Downtown Greenway, Marshall Muse Gallery, Oden Brewing, Radar Brewing Company, SaySo Coffee, SouthEnd Brewing Co., Stock and Grain, 275 N Elm St, Winston-Salem (race start not confirmed)
