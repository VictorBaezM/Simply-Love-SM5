local af = Def.ActorFrame{
	-- GameplayReloadCheck is a kludgy global variable used in ScreenGameplay in.lua to check
	-- if ScreenGameplay is being entered "properly" or being reloaded by a scripted mod-chart.
	-- If we're here in SelectMusic, set GameplayReloadCheck to false, signifying that the next
	-- time ScreenGameplay loads, it should have a properly animated entrance.
	InitCommand=function(self)
		SL.Global.GameplayReloadCheck = false
		generateFavoritesForMusicWheel()
		-- While other SM versions don't need this, Outfox resets the
		-- the music rate to 1 between songs, but we want to be using
		-- the preselected music rate.
		local songOptions = GAMESTATE:GetSongOptionsObject("ModsLevel_Preferred")
		songOptions:MusicRate(SL.Global.ActiveModifiers.MusicRate)
	end,

	PlayerProfileSetMessageCommand=function(self, params)
		if not PROFILEMAN:IsPersistentProfile(params.Player) then
			LoadGuest(params.Player)
		end
		generateFavoritesForMusicWheel()
		ApplyMods(params.Player)
	end,

	PlayerJoinedMessageCommand=function(self, params)
		if not PROFILEMAN:IsPersistentProfile(params.Player) then
			LoadGuest(params.Player)
		end
		ApplyMods(params.Player)
	end,
	CodeMessageCommand=function(self, params)
		if params.Name == "Favorite1" or params.Name == "Favorite2" then
			addOrRemoveFavorite(params.PlayerNumber)
		elseif params.Name == "EscapeFromEventMode" then
			SCREENMAN:GetTopScreen():Cancel()
		end
	end,
	OnCommand=function(self)
		local screen = SCREENMAN:GetTopScreen()
		if screen then
			screen:AddInputCallback(function(event)
				if not event or event.type ~= "InputEventType_FirstPress" then return false end
				local btn = event.DeviceInput and event.DeviceInput.button
				if btn == "DeviceButton_f" or event.GameButton == "Select" then
					local overlay = SCREENMAN:GetTopScreen():GetChild("Overlay")
					local sortMenu = overlay and overlay:GetChild("SortMenu")
					local songSearch = overlay and overlay:GetChild("SongSearch")
					if (sortMenu and sortMenu:GetVisible())
						or (songSearch and songSearch:GetVisible())
						or SL.Global.TopSearchActive
						or SL.Global.RotationModalActive then
						return false
					end
					local p = event.PlayerNumber or GAMESTATE:GetMasterPlayerNumber()
					addOrRemoveFavorite(p)
					local top = SCREENMAN:GetTopScreen()
					if top and top.GetMusicWheel then
						local wheel = top:GetMusicWheel()
						if wheel then
							wheel:Move(1)
							wheel:Move(-1)
							wheel:Move(0)
						end
					end
					return true
				end
				return false
			end)
		end
	end,
	ReloadScreenForMemoryCardsMessageCommand=function(self, params)
		-- Wait some time for the profile screen to finish transitioning
		-- before reloading the screen.
		self:sleep(0.10):queuecommand("Reload")
	end,
	ReloadCommand=function(self)
		SCREENMAN:GetTopScreen():SetNextScreenName("ScreenReloadSSM")
		SCREENMAN:GetTopScreen():StartTransitioningScreen("SM_GoToNextScreen")
	end,
	-- ---------------------------------------------------
	--  first, load files that contain no visual elements, just code that needs to run

	-- MenuTimer code for preserving SSM's timer value when going 
	-- from SSM to a different screen and back to SSM (i.e. returning from PlayerOptions).
	LoadActor("./PreserveMenuTimer.lua"),
	-- Apply player modifiers from profile
	LoadActor("./PlayerModifiers.lua"),

	-- allow stepcharts from multiple styles (single, double, routine) to coexist
	-- in the same music wheel
	LoadActor("./AutoSetStyle.lua"),
	-- ---------------------------------------------------
	-- next, load visual elements; the order of these matters
	-- i.e. content in PerPlayer/Over needs to draw on top of content from PerPlayer/Under

	-- make the MusicWheel appear to cascade down; this should draw underneath P2's PaneDisplay
	LoadActor("./MusicWheelAnimation.lua"),

	-- number of steps, jumps, holds, etc., and high scores associated with the current stepchart
	LoadActor("./PaneDisplay.lua"),

	-- elements we need two of (one for each player) that draw underneath the StepsDisplayList
	-- this includes the stepartist boxes, the density graph, and the cursors.
	LoadActor("./PerPlayer/default.lua"),
	-- The grid for the difficulty picker (normal) or CourseContentsList (CourseMode)
	LoadActor("./StepsDisplayList/default.lua"),

	-- Song's Musical Artist, BPM, Duration
	LoadActor("./SongDescription/SongDescription.lua"),
	-- Banner Art
	LoadActor("./Banner.lua"),

	-- ---------------------------------------------------
	-- finally, load the overlay used for sorting the MusicWheel (and more), hidden by default
	LoadActor("./SortMenu/default.lua"),
	-- a Test Input overlay can (maybe) be accessed from the SortMenu
	LoadActor("./TestInput.lua"),

	-- The GrooveStats leaderboard that can (maybe) be accessed from the SortMenu
	-- This is only added in "dance" mode and if the service is available.
	LoadActor("./Leaderboard.lua"),

	LoadActor("./SongSearch/default.lua"),

	-- Always-visible top search bar with instant live dropdown ([S] or [Tab] or click)
	LoadActor("./TopSearchBar.lua"),
	-- In-game Daily Rotation & Favorites Sync manager ([R] or click or SortMenu)
	LoadActor("./RotationManagerOverlay.lua"),
}

return af
