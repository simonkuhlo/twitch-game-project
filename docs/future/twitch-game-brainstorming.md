# Twitch game brainstorming   
## Idea   
- Perform actions that are being displayed during stream through commands, bits and channel points   
- Actions that need more fine grained control can be done via a private interface (twitch integration or website)   
- Game is in different phases / scenarios based on what scene is selected in OBS   
- Use twitch as an input method and obs as the display   
   
   
## Technical Design   
- "Microservice" architecture with different elements   
- Different services can be run isolated and get a clear communication path   
- A controller / manager application should be included that can still run everything aio, at least user facing   
| <br>Interface / service   <br> |                                           Role   <br> |                            Technology   <br> |            MVP   <br> |
|:-------------------------------|:------------------------------------------------------|:---------------------------------------------|:----------------------|
|                Twitch 1   <br> |                         Controller, user input   <br> | Twitch application (developer portal)   <br> |            Yes   <br> |
|                Twitch 2   <br> |           Provide user UI for advanced actions   <br> |                                     ?   <br> |             No   <br> |
|                   OBS 1   <br> | Provide visuals for certain events and actions   <br> |              OBS browser source         <br> |            Yes   <br> |
|                   OBS 2   <br> |     Control game state based on selected scene   <br> |              OBS websocket connection   <br> |            Yes   <br> |
|                    Game   <br> |                           Game logic & storage   <br> |      API (native (python) or http(s))   <br> | Only prototype   <br> |
|                 Manager   <br> |               Control other services, admin UI   <br> |               Application with Web UI   <br> |            Yes   <br> |

## Game   
The different scenarios use the same shared data and are enabled based on the active scene in OBS. If a scenario is active, available actions get presented to the user in the channel points redemption interface, etc.. That way, busy visuals only get displayed if the state of the stream is fitting. Example: Stream can be more noisy in lobby vs in game   
Possible scenarios could be:   
### Scenario 1   
Description: Database driven looter   
Stream visuals/noise: Little, Only temporary during user actions   
Example Actions: Open chest (channel points)   
- Open chests by redeeming channel points   
- Opening a chest gives the user a random item from a predefined pool   
- Item gets added to the users inventory   
   
### Scenario 2   
Description: Boss fight (auto battler)   
Stream visuals/noise: Permanently ongoing visuals, occupies part of screen constantly   
Example Actions: Heal player, Special attack   
- A visualization of everyones character gets displayed fighting against a boss together   
- Users can impact the fight by spending channel points   
   
### Scenario 3   
Description: PvP Duel,  triggered by users   
Stream visuals/noise: Little, Only temporary during user actions   
Example Actions: None   
- Users can look for a duel using a chat command   
- If 2 users are looking for a duel, a short animation of that duel gets displayed on stream   
- Winner receives something (item, currency, etc.)   
   
   
## Purpose and Goals   
- Explore possibilities for games and similar user interactions integrated into a Twitch stream   
- Explore Twitch input capabilities   
- Explore OBS websocket capabilites   
- Learn about microservice design philosophy   
- Create something fun =)   
   
### Stretch goals   
- Explore advanced twitch widgets / ui options   
- Make a production ready binary that a non technical streamer could set up locally   
   
   
## Technology   
### Programming languages   
- Most confident in: Python, Java   
- Other programming languages are possible if they have overwhelming advantages for the project   
