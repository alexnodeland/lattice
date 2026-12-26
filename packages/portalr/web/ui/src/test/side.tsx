import type { ComponentProps, ReactNode } from "react";
import { AccountMenu } from "../account-menu";
import { Card } from "../card";
import { IconButton } from "../icon-button";
import { glyphs } from "../icons";
import { PageHeader } from "../page-header";
import { PlaceTab, PlaceTabs } from "../place-tabs";
import { SideItem, SideList } from "../side-list";
import { NavLink, SideNav } from "../side-nav";
import { SideShell } from "../side-shell";
import { Switcher } from "../switcher";

const nothing = () => undefined;
const PLACES = [
  ["Home", glyphs.house],
  ["Inbox", glyphs.inbox],
  ["Files", glyphs.files],
  ["Automations", glyphs.zap],
] as const;
const newChat = <IconButton label="New chat" icon={glyphs.compose} render={<a href="#new" />} />;
const switcher = (
  <Switcher
    tenant="rowe"
    workspace="maple"
    tenants={[{ id: "rowe" }]}
    workspaces={[{ id: "maple" }, { id: "office" }]}
    onTenant={nothing}
    onWorkspace={nothing}
  />
);
const search = <IconButton label="Search" icon={glyphs.search} />;
const account = (
  <AccountMenu
    name="Ada Rowe"
    appearance="system"
    onAppearance={nothing}
    colourBlind={false}
    onColourBlind={nothing}
    onSignOut={nothing}
  />
);

/** The app's frame with a household's workspace in it, for the tests and their pictures. */
export function Side({
  chats = 0,
  children = (
    <>
      <PageHeader title="Inbox" />
      <Card>The page beside it</Card>
    </>
  ),
  ...props
}: Partial<ComponentProps<typeof SideShell>> & {
  /** How many more chats than the few it always has. */
  chats?: number;
  children?: ReactNode;
}) {
  return (
    <SideShell
      switcher={switcher}
      search={search}
      start={newChat}
      places={
        <SideNav label="Places">
          {PLACES.map(([place, icon]) => (
            <NavLink
              key={place}
              icon={icon}
              {...(place === "Inbox" && { count: 4 })}
              render={
                <a href={`#${place}`} {...(place === "Inbox" && { "aria-current": "page" })} />
              }
            >
              {place}
            </NavLink>
          ))}
        </SideNav>
      }
      lists={
        <SideList label="Chats" action={newChat}>
          <SideItem mark="waiting" render={<a href="#photos" />}>
            Move the photo library
          </SideItem>
          <SideItem mark="working" render={<a href="#sensor" />}>
            Why the door sensor on the garden side drops out
          </SideItem>
          <SideItem moved render={<a href="#kitchen" />}>
            Kitchen quotes compared
          </SideItem>
          <SideItem render={<a href="#lisbon" />}>Four days in Lisbon</SideItem>
          {Array.from({ length: chats }, (_, at) => `Older chat ${at + 1}`).map((name) => (
            <SideItem key={name} render={<a href={`#${name}`} />}>
              {name}
            </SideItem>
          ))}
          <SideItem rest render={<a href="#chats" />}>
            All chats
          </SideItem>
        </SideList>
      }
      account={account}
      bar={{ start: account, middle: switcher, end: search }}
      tabs={
        <PlaceTabs label="Places">
          {[PLACES[0], ["Chats", glyphs.messageSquare] as const, ...PLACES.slice(1)].map(
            ([place, icon]) => (
              <PlaceTab
                key={place}
                icon={icon}
                {...(place === "Inbox" && { count: 4 })}
                render={
                  <a href={`#${place}`} {...(place === "Inbox" && { "aria-current": "page" })} />
                }
              >
                {place}
              </PlaceTab>
            ),
          )}
        </PlaceTabs>
      }
      {...props}
    >
      {children}
    </SideShell>
  );
}
