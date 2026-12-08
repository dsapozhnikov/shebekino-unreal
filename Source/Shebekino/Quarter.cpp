#include "Quarter.h"
#include "CityView.h"
#include "Camera/CameraComponent.h"
#include "Components/CapsuleComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/InputComponent.h"
#include "Engine/Canvas.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/World.h"
#include "GameFramework/CharacterMovementComponent.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/PlayerStart.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "Modules/ModuleManager.h"
#include <cstdio>

IMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl, Shebekino, "Shebekino");

AQuarterGameMode::AQuarterGameMode()
{
    DefaultPawnClass=AQuarterCharacter::StaticClass(); HUDClass=AQuarterHUD::StaticClass();
}
void AQuarterGameMode::InitGame(const FString& MapName,const FString& Options,FString& Error)
{
    Super::InitGame(MapName,Options,Error);
    auto* W=GetWorld();
    View=W->SpawnActor<ACityView>();
    if(!Walk.Load() || !View || !View->Open())
    {
        UE_LOG(LogTemp,Fatal,TEXT("Incomplete city content: check Route/City, CityTextures and City materials."));
        return;
    }
    FParse::Value(FCommandLine::Get(),TEXT("CityStop="),StartStop);
    StartStop=FMath::Clamp(StartStop,0,Walk.Stops.Num()-1);
    auto* Sun=W->SpawnActor<ADirectionalLight>(FVector::ZeroVector,FRotator(-43,30,0));
    auto* Key=CastChecked<UDirectionalLightComponent>(Sun->GetLightComponent());
    Key->SetMobility(EComponentMobility::Movable); Key->SetIntensity(3.2f);
    Key->SetLightColor(FLinearColor(1.f,.93f,.83f));
    Key->SetDynamicShadowDistanceMovableLight(4800); Key->SetDynamicShadowCascades(2);
    // The street materials already include diffuse sky fill. A live cubemap
    // capture at startup would filter six additional views on the WebGPU device.
    const auto& S=Walk.Stops[StartStop];
    W->SpawnActor<APlayerStart>(S.Feet+FVector(0,0,80),FRotator(0,S.Yaw,0));
}
AQuarterCharacter::AQuarterCharacter()
{
    PrimaryActorTick.bCanEverTick=true;
    GetCapsuleComponent()->InitCapsuleSize(25,78);
    GetCapsuleComponent()->SetCollisionEnabled(ECollisionEnabled::NoCollision);
    auto* Camera=CreateDefaultSubobject<UCameraComponent>(TEXT("WalkingCamera"));
    Camera->SetupAttachment(GetCapsuleComponent()); Camera->SetRelativeLocation(FVector(0,0,78));
    Camera->bUsePawnControlRotation=true; bUseControllerRotationYaw=true;
    GetCharacterMovement()->DefaultLandMovementMode=MOVE_None;
}
void AQuarterCharacter::BeginPlay()
{
    Super::BeginPlay();
    GetCharacterMovement()->DisableMovement();
    if(auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>())
    {
        Selected=CurrentStop=G->StartStop; G->View->Stream(GetActorLocation(),true);
        if(FParse::Param(FCommandLine::Get(),TEXT("VerifyLeninaWalk")))
            BeginRouteCheck();
    }
}
void AQuarterCharacter::BeginRouteCheck()
{
    const auto Route=CityData::Json(TEXT("lenina-route.json"));
    if(!Route) return;
    auto Append=[this](const TArray<TSharedPtr<FJsonValue>>& Points)
    {
        for(const auto& Point:Points)
        {
            const auto P=Point->AsObject();
            const FVector2D Next(P->GetNumberField(TEXT("x"))*100.,P->GetNumberField(TEXT("z"))*100.);
            if(RoutePoints.IsEmpty() || !RoutePoints.Last().Equals(Next,.01))
                RoutePoints.Add(Next);
        }
    };
    Append(Route->GetArrayField(TEXT("axis")));
    Append(Route->GetObjectField(TEXT("museum"))->GetArrayField(TEXT("extension")));
    if(RoutePoints.Num()<2 || FVector2D::Distance(FVector2D(GetActorLocation()),RoutePoints[0])>1.)
    {
        std::puts("LENINA_CHECK FAILED wrong start"); RoutePoints.Reset(); return;
    }
    RouteIndex=1;
    std::puts("LENINA_CHECK START");
}
void AQuarterCharacter::SetupPlayerInputComponent(UInputComponent* Input)
{
    Super::SetupPlayerInputComponent(Input);
    Input->BindAxis("Forward",this,&AQuarterCharacter::Forward);
    Input->BindAxis("Side",this,&AQuarterCharacter::Side);
    Input->BindAxis("Turn",this,&APawn::AddControllerYawInput); Input->BindAxis("Look",this,&APawn::AddControllerPitchInput);
    Input->BindAxis("TurnStick",this,&AQuarterCharacter::TurnStick); Input->BindAxis("LookStick",this,&AQuarterCharacter::LookStick);
    Input->BindKey(EKeys::M,IE_Pressed,this,&AQuarterCharacter::ToggleGuide);
    Input->BindKey(EKeys::E,IE_Pressed,this,&AQuarterCharacter::Use); Input->BindKey(EKeys::Enter,IE_Pressed,this,&AQuarterCharacter::Use);
    Input->BindKey(EKeys::Up,IE_Pressed,this,&AQuarterCharacter::Prev).bConsumeInput=false;
    Input->BindKey(EKeys::Down,IE_Pressed,this,&AQuarterCharacter::Next).bConsumeInput=false;
    Input->BindKey(EKeys::PageDown,IE_Pressed,this,&AQuarterCharacter::PageNext);
    Input->BindKey(EKeys::PageUp,IE_Pressed,this,&AQuarterCharacter::PagePrev);
}
void AQuarterCharacter::LookStick(float V) { if(!Guide) AddControllerPitchInput(V*65*GetWorld()->GetDeltaSeconds()); }
void AQuarterCharacter::TurnStick(float V) { if(!Guide) AddControllerYawInput(V*80*GetWorld()->GetDeltaSeconds()); }
void AQuarterCharacter::Tick(float Dt)
{
    Super::Tick(Dt);
    auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>();
    auto* PC=Cast<APlayerController>(Controller);
    if(!G || !PC || !G->View) return;
    G->View->Stream(GetActorLocation()); DoorCooldown=FMath::Max(0.f,DoorCooldown-Dt);
    PC->bEnableClickEvents=true; PC->bEnableTouchEvents=true;
    if(Guide) return;
    FVector2D InputAxis=Axis;
    double TargetDistance=TNumericLimits<double>::Max();
    if(RoutePoints.IsValidIndex(RouteIndex))
    {
        const auto Delta=RoutePoints[RouteIndex]-FVector2D(GetActorLocation());
        TargetDistance=Delta.Size();
        PC->SetControlRotation(FRotator(0,FVector(Delta,0).Rotation().Yaw,0));
        InputAxis=FVector2D(1,0);
    }
    if(!InputAxis.IsNearlyZero())
    {
        const FRotator R(0,PC->GetControlRotation().Yaw,0);
        const FVector2D A=InputAxis.GetClampedToMaxSize(1);
        const auto Move=R.RotateVector(FVector(A.X,A.Y,0));
        const double Speed=PC->IsInputKeyDown(EKeys::LeftShift)||PC->IsInputKeyDown(EKeys::RightShift)?720:390;
        const FVector2D D(Move.X,Move.Y);
        const auto Here=GetActorLocation();
        FVector2D P(Here.X,Here.Y); float Height=Here.Z-78;
        const double Distance=FMath::Min(TargetDistance,Speed*FMath::Min(Dt,.12f));
        const int32 Steps=FMath::Max(1,FMath::CeilToInt(Distance/12));
        const FVector2D Step=D*(Distance/Steps);
        auto Try=[&](const FVector2D& Q)
        {
            float H;
            if(!G->Walk.Ground(Q,H)||!G->Walk.IsClear(Q)) return false;
            P=Q; Height=H; return true;
        };
        for(int32 I=0;I<Steps;++I)
            if(!Try(P+Step)) { Try(P+FVector2D(Step.X,0)); Try(P+FVector2D(0,Step.Y)); }
        SetActorLocation(FVector(P.X,P.Y,Height+78));
        if(RoutePoints.IsValidIndex(RouteIndex))
        {
            const FVector2D Actual(GetActorLocation());
            const double Moved=FVector2D::Distance(Actual,FVector2D(Here));
            RouteMeters+=Moved/100.;
            if(Moved+.1<Distance)
            {
                std::printf("LENINA_CHECK FAILED blocked %.3f m\n",RouteMeters);
                RoutePoints.Reset();
            }
            else if(FVector2D::Distance(Actual,RoutePoints[RouteIndex])<.01)
            {
                ++RouteIndex;
                if(RouteIndex%20==0 || RouteIndex==RoutePoints.Num())
                    std::printf("LENINA_CHECK %s %.3f m at %.3f %.3f point %d/%d\n",
                        RouteIndex==RoutePoints.Num()?"FINISH":"PROGRESS",RouteMeters,
                        Actual.X/100.,Actual.Y/100.,RouteIndex,RoutePoints.Num());
            }
        }
    }
    NearbyDoor=INDEX_NONE;
    float Nearest=MAX_flt;
    for(int32 I=0;I<G->Walk.Doors.Num();++I)
    {
        const auto& Door=G->Walk.Doors[I]; const float D=FVector::Dist2D(Door.From,GetActorLocation());
        if(D<Door.Range && D<Nearest) { Nearest=D; NearbyDoor=I; }
    }
}
void AQuarterCharacter::ToggleGuide()
{
    Guide=!Guide;
    if(auto* PC=Cast<APlayerController>(Controller))
    {
        PC->bShowMouseCursor=Guide;
        if(Guide) { FInputModeGameAndUI Mode; Mode.SetHideCursorDuringCapture(false); PC->SetInputMode(Mode); }
        else PC->SetInputMode(FInputModeGameOnly());
    }
}
int32 AQuarterCharacter::PageSize() const
{
    int32 Width=0,Height=0; if(auto* PC=Cast<APlayerController>(Controller)) PC->GetViewportSize(Width,Height);
    return FMath::Clamp((Height-138)/32,3,12);
}
void AQuarterCharacter::Select(int32 Delta)
{
    if(!Guide) return;
    auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>();
    const int32 N=G->Walk.Stops.Num(); Selected=(Selected+Delta+N)%N;
}
void AQuarterCharacter::Next(){Select(1);} void AQuarterCharacter::Prev(){Select(-1);}
void AQuarterCharacter::PageNext(){Select(PageSize());} void AQuarterCharacter::PagePrev(){Select(-PageSize());}
void AQuarterCharacter::MoveTo(const FVector& Feet,float Yaw)
{
    SetActorLocation(Feet+FVector(0,0,78),false,nullptr,ETeleportType::TeleportPhysics);
    Controller->SetControlRotation(FRotator(0,Yaw,0)); DoorCooldown=.5;
    GetWorld()->GetAuthGameMode<AQuarterGameMode>()->View->Stream(GetActorLocation(),true);
}
void AQuarterCharacter::Visit(int32 Index)
{
    auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>();
    if(!G->Walk.Stops.IsValidIndex(Index)) return;
    if(Guide) ToggleGuide();
    Selected=CurrentStop=Index;
    const auto& S=G->Walk.Stops[Index]; MoveTo(S.Feet,S.Yaw);
}
void AQuarterCharacter::Use()
{
    if(Guide) { Visit(Selected); return; }
    const auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>();
    if(DoorCooldown<=0 && G->Walk.Doors.IsValidIndex(NearbyDoor))
    {
        const auto& D=G->Walk.Doors[NearbyDoor]; MoveTo(D.To,D.Yaw); NearbyDoor=INDEX_NONE;
    }
}
void AQuarterHUD::DrawHUD()
{
    Super::DrawHUD();
    const auto* G=GetWorld()->GetAuthGameMode<AQuarterGameMode>();
    auto* P=Cast<AQuarterCharacter>(GetOwningPawn());
    if(!Canvas || !G || !P || G->Walk.Stops.IsEmpty()) return;
    UFont* Font=GEngine->GetMediumFont();
    const float W=FMath::Min(570.f,float(Canvas->SizeX)-24);
    const FLinearColor Panel(.025f,.037f,.039f,.90f), Accent(.96f,.72f,.28f,1);
    if(!P->Guide)
    {
        DrawRect(Panel,12,12,185,31); DrawText(TEXT("М · Путеводитель"),FLinearColor::White,22,18,Font);
        AddHitBox({12,12},{185,31},TEXT("Guide"),true);
        if(G->Walk.Doors.IsValidIndex(P->NearbyDoor))
        {
            DrawRect(Panel,12,47,W,29);
            DrawText(TEXT("E · ")+G->Walk.Doors[P->NearbyDoor].Name,Accent,22,52,Font);
            AddHitBox({12,47},{W,29},TEXT("Door"),true);
        }
        else
        {
            const FVector Steps(-6150,-3048,40);
            const float Distance=FVector::Dist2D(Steps,P->GetActorLocation())/100.f;
            if(Distance<72)
            {
                const float Angle=FMath::FindDeltaAngleDegrees(float(P->GetControlRotation().Yaw),float((Steps-P->GetActorLocation()).Rotation().Yaw));
                const TCHAR* Side=FMath::Abs(Angle)>140?TEXT("позади"):Angle>18?TEXT("справа"):Angle< -18?TEXT("слева"):TEXT("впереди");
                const FString Text=Distance<1.2?TEXT("У входа в школу искусств · Ленина, 1"):
                    FString::Printf(TEXT("Школа искусств · %d м · %s"),FMath::RoundToInt(Distance),Side);
                DrawText(Text,FLinearColor::White,16,50,Font);
            }
        }
    }
    else
    {
        const int32 Page=P->PageSize(), First=P->Selected/Page*Page;
        const int32 Rows=FMath::Min(Page,G->Walk.Stops.Num()-First);
        DrawRect(Panel,12,12,W,90+Rows*32);
        DrawText(TEXT("Путеводитель по Шебекино"),Accent,22,20,Font,1.15);
        AddHitBox({12,12},{W,33},TEXT("Guide"),true);
        for(int32 Row=0;Row<Rows;++Row)
        {
            const int32 I=First+Row; const float Y=52+Row*32;
            if(I==P->Selected) DrawRect(FLinearColor(.14f,.21f,.23f,1),16,Y-3,W-8,30);
            DrawText(G->Walk.Stops[I].Name,FLinearColor::White,24,Y,Font);
            AddHitBox({16,Y-3},{W-8,30},FName(*FString::Printf(TEXT("Stop%d"),I)),true);
        }
        const float Y=57+Rows*32;
        DrawText(TEXT("‹ Назад"),Accent,24,Y,Font); DrawText(TEXT("Дальше ›"),Accent,W-87,Y,Font);
        DrawText(FString::Printf(TEXT("%d / %d"),First/Page+1,FMath::DivideAndRoundUp(G->Walk.Stops.Num(),Page)),FLinearColor::White,W*.48f,Y,Font);
        AddHitBox({16,Y-3},{W*.33f,32},TEXT("Prev"),true); AddHitBox({W*.67f,Y-3},{W*.33f,32},TEXT("Next"),true);
    }
    DrawText(TEXT("© OpenStreetMap contributors · ODbL"),FLinearColor::White,14,Canvas->SizeY-22,GEngine->GetSmallFont());
}
void AQuarterHUD::NotifyHitBoxClick(FName Box)
{
    Super::NotifyHitBoxClick(Box);
    auto* P=Cast<AQuarterCharacter>(GetOwningPawn()); if(!P) return;
    if(Box==TEXT("Guide")) P->ToggleGuide();
    else if(Box==TEXT("Door")) P->Use();
    else if(Box==TEXT("Prev")) P->Select(-P->PageSize());
    else if(Box==TEXT("Next")) P->Select(P->PageSize());
    else if(Box.ToString().StartsWith(TEXT("Stop"))) P->Visit(FCString::Atoi(*Box.ToString().Mid(4)));
}
